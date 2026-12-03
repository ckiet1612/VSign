#!/usr/bin/env bash
set -euo pipefail

project_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
shared_database="sqlite:///${project_dir}/data/vsign-platform.db"
reject() { echo "Public runtime: $*" >&2; exit 1; }
[[ "${INFERENCE_PORT:-8000}" == 8000 ]] || reject "use shared port 8000."
[[ "${INFERENCE_HOST:-127.0.0.1}" == 127.0.0.1 ]] || reject "bind to 127.0.0.1 behind the tunnel."
[[ "${DATABASE_URL:-${shared_database}}" == "${shared_database}" ]] || reject "use the shared platform database."
[[ "${LOCAL_ADMIN_ENABLED:-false}" == false ]] || reject "passwordless admin must be disabled."
[[ "${AUTH_REQUIRED:-true}" == true ]] || reject "authentication must be required."
[[ "${AUTH_COOKIE_SECURE:-true}" == true ]] || reject "secure cookies are required for the HTTPS tunnel."
[[ -f "${project_dir}/data/vsign-platform.db" ]] || reject "provision the shared account first; see docs/PUBLIC_LOGIN.md."
# A service bound only to a different address can share this port with the loopback listener.
if lsof -nP -iTCP:8000 -sTCP:LISTEN -Fn 2>/dev/null | awk '
  /^n(127\.0\.0\.1|0\.0\.0\.0|\*|\[::\]):8000$/ { found = 1 }
  END { exit !found }
'; then
  reject "127.0.0.1:8000 is already in use; do not start a duplicate."
fi

export APP_ENV=production AUTH_REQUIRED=true LOCAL_ADMIN_ENABLED=false AUTH_COOKIE_SECURE=true
export INFERENCE_HOST=127.0.0.1 INFERENCE_PORT=8000 DATABASE_URL="${shared_database}"
export DATABASE_AUTO_CREATE=false MODEL_DEPLOYMENT_WORKER=false COLLECTION_ENABLED=false DEV_TEST_ENABLED=false
export ALLOWED_ORIGINS="https://vsign.io.vn,http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174,http://localhost:5175,http://127.0.0.1:5175,http://localhost:5176,http://127.0.0.1:5176"
# Shared with the Modal GPU runtime (scripts/deploy_modal.sh); without it the Mac serves recognition alone.
if [[ -f "${project_dir}/data/inference-token-secret" ]]; then
  export INFERENCE_TOKEN_SECRET_FILE="${project_dir}/data/inference-token-secret"
fi
unset INFERENCE_TOKEN_SECRET RUNTIME_ROLE
# TURN relay for counter displays on other networks; the HTTPS tunnel does not carry WebRTC's UDP media.
if [[ -f "${project_dir}/data/display-ice-servers.json" ]]; then
  export DISPLAY_ICE_SERVERS="$(cat "${project_dir}/data/display-ice-servers.json")"
fi
# A Cloudflare TURN key, turned into short-lived relay credentials; with it the list above is only the fallback.
unset CLOUDFLARE_TURN_KEY_ID CLOUDFLARE_TURN_API_TOKEN CLOUDFLARE_TURN_KEY_FILE
if [[ -f "${project_dir}/data/cloudflare-turn.json" ]]; then
  export CLOUDFLARE_TURN_KEY_FILE="${project_dir}/data/cloudflare-turn.json"
fi
unset BOOTSTRAP_ADMIN_EMAIL BOOTSTRAP_ADMIN_PASSWORD BOOTSTRAP_ADMIN_NAME
exec bash "${project_dir}/scripts/run_coreml_local.sh"
