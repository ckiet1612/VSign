"""Cookie-free HTTP checks and bounded, credential-free stability evidence."""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import time
import urllib.error
import urllib.request


def request(url, method="GET"):
    req = urllib.request.Request(url, method=method, data=b"" if method == "POST" else None,
                                 headers={"Origin": "https://vsign.io.vn",
                                          "User-Agent": "Mozilla/5.0 VSign-Windows-Checks/1.0"})
    try:
        try:
            response = urllib.request.urlopen(req, timeout=8)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            body = response.read(262144)
            result = {"status": response.status,
                      "cors_origin": response.headers.get("Access-Control-Allow-Origin"),
                      "cors_credentials": response.headers.get("Access-Control-Allow-Credentials")}
            if b"1033" in body:
                result["cloudflare_error"] = 1033
            return result, body
    except Exception as exc:
        return {"status": None, "error_type": type(exc).__name__}, b""


def sample(public):
    checks = {}
    for name, method, path in (("health", "GET", "/health"), ("auth", "GET", "/api/v1/auth/me"),
                               ("token", "POST", "/api/v1/inference/token"),
                               ("policy", "GET", "/api/v1/inference/modal-policy")):
        checks[name], _ = request(public + path, method)
    checks["local"], _ = request("http://127.0.0.1:8000/health")
    _, metrics = request("http://127.0.0.1:20241/metrics")
    connections = re.search(rb"^cloudflared_tunnel_ha_connections\s+(\d+)", metrics, re.M)
    expected = {"health": 200, "auth": 401, "token": 401, "policy": 401, "local": 200}
    return {"time": dt.datetime.now().astimezone().isoformat(), "checks": checks,
            "tunnel_connections": int(connections[1]) if connections else None,
            "ok": all(checks[k]["status"] == v for k, v in expected.items()) and
                  all(checks[k]["cors_origin"] == "https://vsign.io.vn" and
                      checks[k]["cors_credentials"] == "true" for k in ("health", "auth", "token", "policy"))}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--public", default="https://api-windows.vsign.io.vn")
    parser.add_argument("--minutes", type=float, default=0)
    parser.add_argument("--interval", type=float, default=30)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    started = time.monotonic()
    samples = []
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
    while True:
        row = sample(args.public)
        samples.append(row)
        line = json.dumps(row)
        print(line, flush=True)
        if args.output:
            with args.output.open("a", encoding="utf-8") as stream:
                stream.write(line + "\n")
        remaining = args.minutes * 60 - (time.monotonic() - started)
        if remaining <= 0:
            break
        time.sleep(min(args.interval, remaining))
    metadata_status, raw = request("http://127.0.0.1:8000/metadata")
    try:
        metadata = json.loads(raw)
        allowed = ("backend", "gpu_name", "model_version", "input_framing", "frame_width", "frame_height")
        details = {k: metadata.get(k) for k in allowed}
        details["labels_sha256"] = hashlib.sha256(json.dumps(metadata.get("labels"), ensure_ascii=False).encode()).hexdigest()
    except (ValueError, UnicodeError):
        details = {"status": metadata_status["status"]}
    summary = {"elapsed_seconds": round(time.monotonic() - started, 1), "samples": len(samples),
               "passed": sum(row["ok"] for row in samples), "metadata": details,
               "minimum_tunnel_connections": min((r["tunnel_connections"] for r in samples if r["tunnel_connections"] is not None), default=None)}
    if args.output:
        args.output.with_suffix(".summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary), flush=True)
    return 0 if all(row["ok"] for row in samples) else 1


if __name__ == "__main__":
    raise SystemExit(main())
