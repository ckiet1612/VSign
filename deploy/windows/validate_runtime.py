"""Validate existing Windows resources without printing credentials."""
import argparse
import hashlib
import json
from pathlib import Path


def validate(root: Path) -> dict:
    key_path = root / "data/cloudflare-turn.json"
    secret_path = root / "data/inference-token-secret"
    for path in (key_path, secret_path):
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Missing or linked file: {path.name}")
        if path.read_bytes().startswith(b"\xef\xbb\xbf"):
            raise ValueError(f"BOM is not allowed: {path.name}")
    raw = key_path.read_bytes()
    if len(raw) >= 4096:
        raise ValueError("TURN key file must be smaller than 4 KB")
    try:
        key = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeError):
        raise ValueError("Invalid TURN key JSON") from None
    if not isinstance(key, dict) or set(key) != {"key_id", "api_token"}:
        raise ValueError("TURN key file must contain exactly key_id and api_token")
    if not all(isinstance(v, str) and v.strip() for v in key.values()):
        raise ValueError("TURN key values must be nonempty strings")
    raw = secret_path.read_bytes()
    secret = raw.strip()
    if not 32 <= len(raw) <= 256 or not secret.isascii() or len(secret.splitlines()) != 1:
        raise ValueError("Secret must be one ASCII line, 32-256 bytes, without BOM")
    fingerprint = hashlib.sha256(secret).hexdigest()[:12]
    if len(secret) != 64 or fingerprint != "6aa4623be037":
        raise ValueError("Secret fingerprint does not match the existing Mac/Modal runtime")
    model = root / "ml/artifacts/sales30_personal_v3_bodycrop_curated"
    with (model / "best.pt").open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != "f127fd02732c810d9ac138b9f1ef53ae28794352e655d5975d79503427d4d217":
        raise ValueError("Model checksum differs; do not replace it automatically")
    for name in ("labels.json", "calibration.json"):
        if not (model / name).is_file():
            raise ValueError(f"Missing model artifact: {name}")
    if not (root / "data/vsign-platform.db").is_file():
        raise ValueError("Existing platform database is missing; do not create one")
    token = root / "data/cloudflare-tunnel-token"
    if token.is_symlink() or not token.is_file() or not token.read_bytes().strip():
        raise ValueError("Existing tunnel token file is missing or invalid")
    return {"secret_length": len(secret), "secret_sha256_prefix": fingerprint,
            "model_sha256": digest, "summary_present": (model / "summary.json").is_file()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--resource-root", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(validate(args.resource_root.resolve())))
    except (ValueError, OSError) as exc:
        # JSON parser errors can contain input data; validation above replaces those.
        raise SystemExit(str(exc)) from None
