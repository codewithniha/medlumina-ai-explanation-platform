#!/usr/bin/env bash
set -euo pipefail

frontend="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
workspace="$(cd -- "$frontend/.." && pwd)"
python="$workspace/.venv/bin/python"
state="$workspace/.medlumina-live"

[[ -x "$python" ]] || { printf '%s\n' 'The private model Python environment is missing.' >&2; exit 1; }
[[ -f "$frontend/.next/BUILD_ID" ]] || { printf '%s\n' 'Run npm run build in the frontend checkout first.' >&2; exit 1; }
command -v node >/dev/null || { printf '%s\n' 'Node.js 22 must be on PATH.' >&2; exit 1; }

umask 077
mkdir -p "$state"
if [[ ! -s "$state/token" ]]; then
  (set -o noclobber; "$python" -c 'import secrets; print(secrets.token_urlsafe(48))' > "$state/token")
fi
MEDLUMINA_PRIVATE_TOKEN="$(cat "$state/token")"
export MEDLUMINA_PRIVATE_TOKEN
export PYTHONPATH="$frontend:$workspace"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 NEXT_TELEMETRY_DISABLED=1

cd "$frontend"
"$python" -m uvicorn backend.live.service:app --host 127.0.0.1 --port 8090 --no-access-log &
backend_pid=$!
node node_modules/next/dist/bin/next start --hostname 127.0.0.1 --port 3000 &
frontend_pid=$!
cleanup() {
  kill "$backend_pid" "$frontend_pid" 2>/dev/null || true
  wait "$backend_pid" "$frontend_pid" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
wait -n "$backend_pid" "$frontend_pid"
