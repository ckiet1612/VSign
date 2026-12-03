#!/usr/bin/env bash
set -euo pipefail

# Run via sudo after uploading the verified runtime, model and secret to a private stage directory.
stage="${1:?Usage: install_runtime.sh STAGE_DIRECTORY}"
if [[ "$EUID" -ne 0 ]]; then
  echo "Run this installer with sudo." >&2
  exit 1
fi
for name in runtime.tar.gz inference.env inference-token-secret best.pt labels.json calibration.json summary.json; do
  test -s "$stage/$name"
done
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader
if ! id vsign >/dev/null 2>&1; then
  useradd --system --user-group --no-create-home --shell /usr/sbin/nologin vsign
fi
install -d -m 755 /opt/vsign /opt/vsign/runtime /opt/vsign/model /opt/vsign/python
install -d -m 750 -o root -g vsign /etc/vsign
tar -xzf "$stage/runtime.tar.gz" -C /opt/vsign/runtime
install -m 644 /opt/vsign/runtime/deploy/aws/nvidia.conf /etc/modules-load.d/vsign-nvidia.conf
for name in best.pt labels.json calibration.json summary.json; do
  install -m 644 "$stage/$name" "/opt/vsign/model/$name"
done
PYTHONPATH=/opt/vsign/runtime python3 -c 'from pathlib import Path; from scripts.prepare_aws_runtime import verified_model; print("Verified model:", verified_model(Path("/opt/vsign/model"))["model_version"])'
install -m 640 -o root -g vsign "$stage/inference.env" /etc/vsign/inference.env
install -m 640 -o root -g vsign "$stage/inference-token-secret" /etc/vsign/inference-token-secret
python3 -m venv /opt/vsign/tools
/opt/vsign/tools/bin/pip install --disable-pip-version-check 'uv==0.9.7'
export UV_PYTHON_INSTALL_DIR=/opt/vsign/python
export UV_CACHE_DIR=/opt/vsign/cache
uv=/opt/vsign/tools/bin/uv
if [[ ! -x /opt/vsign/.venv/bin/python ]]; then
  "$uv" venv --python 3.11 /opt/vsign/.venv
fi
"$uv" pip install --python /opt/vsign/.venv/bin/python \
  -r /opt/vsign/runtime/services/inference/requirements.txt
"$uv" pip install --python /opt/vsign/.venv/bin/python \
  'torch==2.0.0' 'torchvision==0.15.1' 'nvidia-cuda-nvrtc-cu11==11.7.99' \
  --index-url https://download.pytorch.org/whl/cu118 --extra-index-url https://pypi.org/simple \
  --index-strategy unsafe-best-match

nvrtc_dir=/opt/vsign/.venv/lib/python3.11/site-packages/nvidia/cuda_nvrtc/lib
nvrtc_lib="$(find "$nvrtc_dir" -maxdepth 1 -type f -name 'libnvrtc.so.*' -print -quit)"
test -n "$nvrtc_lib"
ln -sfn "$nvrtc_lib" "$nvrtc_dir/libnvrtc.so"
chmod -R a+rX /opt/vsign/python /opt/vsign/.venv /opt/vsign/runtime
install -m 644 /opt/vsign/runtime/deploy/aws/vsign-inference.service /etc/systemd/system/vsign-inference.service
systemctl daemon-reload
systemctl enable vsign-inference
systemctl restart vsign-inference
if [[ -s "$stage/caddy.env" ]]; then
  install -m 644 "$stage/caddy.env" /etc/default/vsign-caddy
  install -d -m 755 /etc/systemd/system/caddy.service.d
  install -m 644 /opt/vsign/runtime/deploy/aws/caddy.service.conf /etc/systemd/system/caddy.service.d/vsign.conf
  install -m 644 /opt/vsign/runtime/deploy/aws/Caddyfile /etc/caddy/Caddyfile
  env "$(tr -d '\n' < "$stage/caddy.env")" caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
  systemctl daemon-reload
  systemctl enable caddy
  systemctl restart caddy
fi
# The uploaded HMAC secret is no longer needed in the SSH user's staging directory.
rm -f "$stage/inference-token-secret"
systemctl --no-pager --full status vsign-inference
