"""ICE servers handed to counter displays.

Without a Cloudflare TURN key this is the configured list (DISPLAY_ICE_SERVERS). With one, the server asks
Cloudflare for short-lived TURN credentials, shares them across connections while they have plenty of life
left, and lets each open connection know when its own are about to run out.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable, Optional

logger = logging.getLogger(__name__)

CLOUDFLARE_TURN_URL = 'https://rtc.live.cloudflare.com/v1/turn/keys/{key_id}/credentials/generate-ice-servers'
# Cloudflare's maximum. Cloudflare drops a relay soon after the credential it was opened with expires.
CREDENTIAL_TTL_SECONDS = 48 * 60 * 60
# A new connection is given credentials with at least this much life left; otherwise new ones are fetched.
REUSE_SECONDS = 24 * 60 * 60
# An open connection is sent new credentials once its own have less than this left.
REFRESH_SECONDS = 12 * 60 * 60
# After a failed request, connections keep what they have (or STUN) and the request is tried again this much later.
RETRY_SECONDS = 5 * 60
REQUEST_TIMEOUT_SECONDS = 5
ICE_URL = re.compile(r'^(stun|stuns|turn|turns):')
# Browsers refuse port 53, so such a URL only costs a timeout while gathering.
DNS_PORT = re.compile(r':53(\?|$)')


@dataclass(frozen=True)
class IceGrant:
    servers: tuple[dict, ...]
    # On the provider's clock; infinite for the configured list, which never expires.
    expires_at: float


def _ice_servers(payload) -> Optional[tuple[dict, ...]]:
    """The iceServers of a Cloudflare reply, keeping only fields and URLs a browser will use, or None if malformed."""
    entries = payload.get('iceServers') if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        return None
    servers = []
    for entry in entries:
        if not isinstance(entry, dict):
            return None
        urls = entry.get('urls')
        urls = [urls] if isinstance(urls, str) else urls
        if not isinstance(urls, list) or not all(isinstance(url, str) and ICE_URL.match(url) for url in urls):
            return None
        urls = [url for url in urls if not DNS_PORT.search(url)]
        if not urls:
            continue
        server = {'urls': urls}
        for key in ('username', 'credential'):
            if isinstance(entry.get(key), str):
                server[key] = entry[key]
        servers.append(server)
    has_turn = any(url.startswith('turn') and 'credential' in server for server in servers for url in server['urls'])
    return tuple(servers) if has_turn else None


Post = Callable[[str, dict, bytes], tuple[int, bytes]]


def post_json(url: str, headers: dict, body: bytes) -> tuple[int, bytes]:
    """POST with the standard library: the CoreML runtime's environment has no HTTP client package."""
    # Cloudflare refuses urllib's default User-Agent (error 1010) before looking at the key.
    request = urllib.request.Request(url, data=body, method='POST', headers={
        **headers, 'Content-Type': 'application/json', 'User-Agent': 'vsign-display/1.0'})
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return response.status, response.read(65536)
    except urllib.error.HTTPError as exc:
        return exc.code, b''


class DisplayIceServers:
    def __init__(self, configured: tuple[dict, ...], key_id: Optional[str] = None, api_token: Optional[str] = None,
                 clock: Callable[[], float] = time.monotonic, post: Post = post_json):
        self.configured = configured
        self.key_id = key_id
        self.api_token = api_token
        self.clock = clock
        self.post = post
        self.cached: Optional[IceGrant] = None
        self.retry_at = -math.inf
        # Made on first use: on Python 3.9 a lock belongs to the loop current when it is created.
        self.lock: Optional[asyncio.Lock] = None

    @classmethod
    def from_settings(cls, settings) -> 'DisplayIceServers':
        return cls(settings.display_ice_servers, settings.cloudflare_turn_key_id, settings.cloudflare_turn_api_token)

    @property
    def uses_cloudflare(self) -> bool:
        return bool(self.key_id and self.api_token)

    def needs_refresh(self, grant: IceGrant) -> bool:
        return grant.expires_at - self.clock() < REFRESH_SECONDS

    async def current(self) -> IceGrant:
        if not self.uses_cloudflare:
            return IceGrant(self.configured, math.inf)
        if self._fresh():
            return self.cached
        if self.lock is None:
            self.lock = asyncio.Lock()
        async with self.lock:
            if self._fresh():
                return self.cached
            now = self.clock()
            if now >= self.retry_at:
                servers = await self._fetch()
                if servers is not None:
                    self.cached = IceGrant(servers, now + CREDENTIAL_TTL_SECONDS)
                    return self.cached
                self.retry_at = now + RETRY_SECONDS
            if self.cached is not None and self.cached.expires_at - now > RETRY_SECONDS:
                return self.cached
            # Still worth handing out: STUN alone connects most counters, and the connection asks again later.
            return IceGrant(self.configured, now + RETRY_SECONDS)

    def _fresh(self) -> bool:
        return self.cached is not None and self.cached.expires_at - self.clock() > REUSE_SECONDS

    async def _fetch(self) -> Optional[tuple[dict, ...]]:
        try:
            status, body = await asyncio.to_thread(
                self.post, CLOUDFLARE_TURN_URL.format(key_id=self.key_id),
                {'Authorization': f'Bearer {self.api_token}'}, json.dumps({'ttl': CREDENTIAL_TTL_SECONDS}).encode())
        except Exception as exc:  # noqa: BLE001 - no reply from Cloudflare must ever break a counter connection
            logger.warning('Cloudflare TURN credentials unavailable: %s', type(exc).__name__)
            return None
        if status not in (200, 201):
            logger.warning('Cloudflare TURN credentials refused: HTTP %s', status)
            return None
        try:
            servers = _ice_servers(json.loads(body))
        except ValueError:
            servers = None
        if servers is None:
            logger.warning('Cloudflare TURN credentials: unexpected reply')
        return servers
