# Shared local and public login on port 8000

The login screen mounts before the workspace when `AUTH_REQUIRED=true`.
The backend uses the existing Argon2 password hashes, HTTP-only session cookie,
login rate limit, origin checks and role permissions. Runtime HTTP operations
and the inference WebSocket also require a session in this mode. Health and
model metadata remain readable without login.

Short usernames resolve to `<username>@vsign.invalid` internally; the existing
email login still works. No new database column is required. Public signup is
not enabled. Existing accounts are never reset or promoted by provisioning.

## 1. Prepare the shared account

Run from the repository root:

```bash
PYTHONPATH=services/inference:. .venv/bin/python -m app.provision_admin \
  --database-url "sqlite:///$(pwd)/data/vsign-platform.db" \
  --username vsignadmin --initialize
```

For a new account, enter a strong password twice at the hidden prompts. The password
is not stored in source, frontend bundles, command arguments or documentation.
The explicit short-password exception applies only to this provisioning
command; normal bootstrap and invitation password requirements are unchanged.
Do not use a predictable temporary password for real public administration.

The shared runtime uses `data/vsign-platform.db`, preserving existing local
workspace and model records. The account has the `system_admin` role. Existing
accounts are never reset by this command. During the one-time migration from
port 8004, back up both databases and copy only the public account and its
membership if absent; keep `data/vsign-public.db` unchanged. Do not copy old
sessions or overwrite existing users. Sign in again after the migration.

## 2. Start the shared runtime

```bash
bash scripts/run_public_local.sh
```

This loads the existing model at `127.0.0.1:8000` for both local and public
clients. Stop the old passwordless process on 8000 before starting this launcher.
It does not switch a model pointer or enable a deployment worker. Collection and
Dev/Test remain off. The allowed browser origins are `https://vsign.io.vn` and
loopback frontend ports 5173-5176. Authentication is mandatory for both clients.
The shared database must already be provisioned and migrated.

For the local frontend, use `http://127.0.0.1:5174` with all backend URLs on
`127.0.0.1:8000`, including `ws://127.0.0.1:8000/ws/inference`. Keep the hostname
consistent; do not mix localhost and 127.0.0.1 for cookie-based sessions. Secure
cookies stay enabled; use a browser that accepts Secure cookies on trustworthy
loopback origins, or use HTTPS locally. Never disable Secure cookies for public use.

## 3. Configure the tunnel only after checking authentication

First, `GET http://127.0.0.1:8000/api/v1/auth/me` without cookies must return
401, not a local-admin identity. Health must return OK.

In Cloudflare, set:

| Field | Value |
| --- | --- |
| Subdomain | `api` |
| Domain | `vsign.io.vn` |
| Path | empty |
| Service URL | `http://127.0.0.1:8000` |

Only change the tunnel after port 8000 rejects anonymous users. Stop the retired
8004 runtime after verifying the public hostname. The legacy passwordless admin
launcher now defaults to port 8005 and refuses port 8000; never tunnel that launcher.

## 4. Configure Vercel and redeploy

```text
VITE_PLATFORM_HTTP_URL=https://api.vsign.io.vn
VITE_INFERENCE_HTTP_URL=https://api.vsign.io.vn
VITE_INFERENCE_WS_URL=wss://api.vsign.io.vn/ws/inference
VITE_PLATFORM_AUTH_REQUIRED=true
```

Do not enable `VITE_PUBLIC_DEMO`; it deliberately skips the workspace login.
Use `https://vsign.io.vn` to log in: the unrelated `vercel.app` address is not
an allowed origin and is cross-site for the API's SameSite=Lax cookie.
All frontend variables are public; never add an admin password to Vercel.

Code changes must reach the branch Vercel builds before redeploying. Local
verification does not mean the public site has been updated. Keep the backend
and tunnel running, then test wrong password, correct login, reload, logout,
and anonymous API/WebSocket denial over the real HTTPS hostname.

## 5. Update backend code

Test changes before restarting this shared runtime. Stop only its launcher,
then run `bash scripts/run_public_local.sh` again. Both local and public clients
are interrupted during the restart. Pushing Git does not restart this Mac backend.
Database migrations and model promotion still require their existing explicit
procedures; restarting does not perform either operation.

On this Mac, the `vn.vsign.backend` LaunchAgent was moved out of the synced
checkout on 2026-11-18 after File Provider offloading blocked startup. The
active runtime root is `~/Library/Application Support/VSign/runtime`; its
launcher and code are in `backend-release/`, the Core ML environment is in
`coreml-venv/`, and the authoritative SQLite database is
`backend-release/data/vsign-platform.db`. The original database in the checkout
is a snapshot from before recovery. Deploy future backend code to the active
release directory and preserve its database, runtime configuration and model
artifacts before restarting the LaunchAgent.

## 6. Tunnel recovery on 2026-11-03

The frontend returned 200 and the local backend was healthy, but the public API
returned Cloudflare 530 / error 1033. The old system connector repeatedly timed
out over QUIC; its configured token file was also missing. The user supplied a
token through private input, verified to belong to the existing VSign tunnel.
No tunnel, DNS route, backend auth policy, or database was recreated.

The replacement runs as the user's LaunchAgent `vn.vsign.tunnel`, with HTTP/2,
automatic edge IP selection, and metrics bound only to loopback. Its plist is
`~/Library/LaunchAgents/vn.vsign.tunnel.plist`. The token is outside the repo at
`~/Library/Application Support/VSign/cloudflared/token` (0600, parent 0700).
Never print the token, place it in `VITE_*`, or commit it.

```bash
launchctl print "gui/$(id -u)/vn.vsign.tunnel"
launchctl kickstart -k "gui/$(id -u)/vn.vsign.tunnel"
tail -n 30 ~/Library/Logs/VSign/cloudflared.err.log
```

It starts when this user logs in and restarts if the connector exits. This does
not keep the Mac awake or replace its network connection. The Mac backend must
remain available on loopback port 8000. The temporary recovery connector was
stopped before checking the managed connector through the public hostname.

Public verification after recovery: frontend and API health 200, metadata CORS
with credentials allowed only for the configured origin, login preflight 200,
anonymous auth/me and token issuance 401, anonymous inference WebSocket 403,
and a locally signed test token completed an authenticated WSS round trip.
Production Mac metadata matched AWS. This did not test a real user's browser
login, camera capture, or deploy a new frontend build.

The old root job `system/com.cloudflare.cloudflared` was not modified: changing
it requires administrator rights, which were unavailable to this session. After
confirming the new user agent works, an administrator can retire that old VSign
job (not other cloudflared processes):

```bash
sudo launchctl disable system/com.cloudflare.cloudflared
sudo launchctl bootout system/com.cloudflare.cloudflared
```
