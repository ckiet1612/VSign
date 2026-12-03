"""Prepare a verified, private AWS deployment bundle without printing secrets."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def verified_model(model_dir: Path) -> dict:
    summary = json.loads((model_dir / "summary.json").read_text())
    labels = json.loads((model_dir / "labels.json").read_text())
    expected = json.loads((ROOT / "contracts/v1/sales30.labels.json").read_text())
    if not summary.get("deployment_gate_passed"):
        raise ValueError("Checkpoint has not passed its deployment gate")
    if labels != expected + ["Không ký hiệu"]:
        raise ValueError("Unexpected label map")
    if hashlib.sha256((model_dir / "best.pt").read_bytes()).hexdigest() != summary["best_sha256"]:
        raise ValueError("Checkpoint SHA256 mismatch")
    if summary.get("input_framing", "center-square") not in {"center-square", "trim-bodycrop-v1"}:
        raise ValueError("Invalid input framing")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, default=ROOT / "ml/artifacts/sales30_personal_v3_bodycrop_curated")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--hostname", help="Public DNS hostname for the Caddy TLS proxy")
    args = parser.parse_args()
    if args.hostname and not re.fullmatch(r"(?=.{1,253}$)[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", args.hostname):
        parser.error("Invalid public hostname")
    summary = verified_model(args.model_dir)
    args.output.mkdir(parents=True, exist_ok=True, mode=0o700)
    args.output.chmod(0o700)
    secret = ROOT / "data/inference-token-secret"
    if secret.is_symlink() or not secret.is_file() or not 32 <= len(secret.read_text().strip()) <= 256:
        raise ValueError("Missing or invalid existing inference token secret")
    values = {
        "APP_ENV": "production", "RUNTIME_ROLE": "inference_only", "INFERENCE_BACKEND": "pytorch",
        "PYTORCH_DEVICE": "cuda", "PYTORCH_MODEL_PATH": "/opt/vsign/model/best.pt",
        "LABEL_MAP_PATH": "/opt/vsign/model/labels.json", "DECISION_POLICY_PATH": "/opt/vsign/model/calibration.json",
        "MODEL_VERSION": summary["model_version"], "INPUT_FRAMING": summary.get("input_framing", "center-square"),
        "LABELS_VERIFIED": "true", "CONFIDENCE_THRESHOLD": "0.40", "MARGIN_THRESHOLD": "0.0",
        "LEAD_THRESHOLD": "0.15", "WORKSPACE_ID": os.getenv("WORKSPACE_ID", "local"),
        "ALLOWED_ORIGINS": "https://vsign.io.vn,http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174,http://localhost:5175,http://127.0.0.1:5175,http://localhost:5176,http://127.0.0.1:5176",
        "DATABASE_URL": "sqlite:///:memory:", "COLLECTION_ENABLED": "false", "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUNBUFFERED": "1", "PYTHONPATH": "/opt/vsign/runtime/services/inference:/opt/vsign/runtime",
        "LD_LIBRARY_PATH": "/opt/vsign/.venv/lib/python3.11/site-packages/nvidia/cuda_nvrtc/lib:/opt/vsign/.venv/lib/python3.11/site-packages/torch/lib",
        "INFERENCE_TOKEN_SECRET_FILE": "/etc/vsign/inference-token-secret",
    }
    files = [("inference.env", "".join(f"{key}={value}\n" for key, value in values.items())),
             ("inference-token-secret", secret.read_text().strip() + "\n")]
    if args.hostname:
        files.append(("caddy.env", f"VSIGN_GPU_HOST={args.hostname}\n"))
    for name, content in files:
        target = args.output / name
        with open(target, "w", opener=lambda path, flags: os.open(path, flags, 0o600)) as stream:
            stream.write(content)
        target.chmod(0o600)
    print(json.dumps({"model_version": summary["model_version"], "sha256": summary["best_sha256"],
                      "output": str(args.output)}, indent=2))


if __name__ == "__main__":
    main()
