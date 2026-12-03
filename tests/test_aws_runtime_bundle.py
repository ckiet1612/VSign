import hashlib
import json

import pytest

from scripts import prepare_aws_runtime as bundle


@pytest.fixture
def model(tmp_path, monkeypatch):
    contract = tmp_path / "contracts/v1"
    contract.mkdir(parents=True)
    (contract / "sales30.labels.json").write_text(json.dumps(["test-label"]))
    model_dir = tmp_path / "model"
    model_dir.mkdir()
    checkpoint = b"synthetic checkpoint for bundle tests"
    (model_dir / "best.pt").write_bytes(checkpoint)
    (model_dir / "labels.json").write_text(json.dumps(["test-label", "Không ký hiệu"]))
    summary = {"deployment_gate_passed": True, "model_version": "synthetic-v1",
               "best_sha256": hashlib.sha256(checkpoint).hexdigest(), "input_framing": "trim-bodycrop-v1"}
    (model_dir / "summary.json").write_text(json.dumps(summary))
    monkeypatch.setattr(bundle, "ROOT", tmp_path)
    return model_dir, summary


def test_verified_bundle_reuses_the_checkpoint_gate_and_hash(model):
    directory, summary = model
    assert bundle.verified_model(directory) == summary
    (directory / "best.pt").write_bytes(b"changed")
    with pytest.raises(ValueError, match="SHA256"):
        bundle.verified_model(directory)


@pytest.mark.parametrize("field,value", [("deployment_gate_passed", False), ("input_framing", "invalid")])
def test_bundle_rejects_unapproved_model_settings(model, field, value):
    directory, summary = model
    summary[field] = value
    (directory / "summary.json").write_text(json.dumps(summary))
    with pytest.raises(ValueError):
        bundle.verified_model(directory)


def test_bundle_rejects_changed_labels(model):
    directory, _ = model
    (directory / "labels.json").write_text(json.dumps(["other"]))
    with pytest.raises(ValueError, match="label map"):
        bundle.verified_model(directory)


def test_preparation_writes_private_config_without_printing_secret(model, tmp_path, monkeypatch, capsys):
    directory, _ = model
    (tmp_path / "data").mkdir()
    secret = "synthetic-test-only-not-a-real-secret-12345"
    (tmp_path / "data/inference-token-secret").write_text(secret)
    output = tmp_path / "private-stage"
    monkeypatch.setattr("sys.argv", ["prepare", "--model-dir", str(directory), "--output", str(output),
                                     "--hostname", "gpu.example.com"])
    bundle.main()
    assert secret not in capsys.readouterr().out
    assert (output / "inference-token-secret").read_text().strip() == secret
    for name in ("inference.env", "inference-token-secret"):
        assert (output / name).stat().st_mode & 0o777 == 0o600
    assert output.stat().st_mode & 0o777 == 0o700
    environment = (output / "inference.env").read_text()
    assert "RUNTIME_ROLE=inference_only\n" in environment
    assert secret not in environment
    assert (output / "caddy.env").read_text() == "VSIGN_GPU_HOST=gpu.example.com\n"


def test_preparation_rejects_hostname_environment_injection(model, tmp_path, monkeypatch):
    directory, _ = model
    monkeypatch.setattr("sys.argv", ["prepare", "--model-dir", str(directory), "--output", str(tmp_path / "stage"),
                                     "--hostname", "example.com\nOTHER=value"])
    with pytest.raises(SystemExit):
        bundle.main()
