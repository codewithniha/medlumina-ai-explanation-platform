#!/usr/bin/env bash
set -euo pipefail

frontend="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
workspace="$(cd -- "$frontend/.." && pwd)"
python="$workspace/.venv/bin/python"
state="$workspace/.medlumina-live"

[[ -x "$python" ]] || { printf '%s\n' 'The private model Python environment is missing.' >&2; exit 1; }
umask 077
mkdir -p "$state"
exec 9>"$state/start.lock"
launcher_active=0
flock -n -E 10 9 || launcher_active=$?
case "$launcher_active" in
  0|10) ;;
  *) exit "$launcher_active" ;;
esac

status=0
"$python" - "$launcher_active" <<'PYTHON' || status=$?
import http.client
import json
import socket
import sys

HOST = "127.0.0.1"
APP_URL = f"http://{HOST}:3000"


def port_in_use(port):
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex((HOST, port)) == 0


def medlumina_ready():
    connection = http.client.HTTPConnection(HOST, 3000, timeout=2)
    try:
        connection.request("GET", "/api/health")
        response = connection.getresponse()
        if response.status != 200:
            return False
        health = json.loads(response.read(4096))
        return isinstance(health, dict) and (
            health.get("ready") is True
            and health.get("device") == "cuda"
            and health.get("modeled") == 13
        )
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        connection.close()


occupied = [port for port in (3000, 8090) if port_in_use(port)]
if 3000 in occupied and medlumina_ready():
    print(f"MedLumina is already running. Open {APP_URL}.")
    sys.exit(10)
if sys.argv[1] == "10":
    print(f"A MedLumina launcher is active. Check readiness at {APP_URL}/api/health.")
    sys.exit(10)
if occupied:
    ports = ", ".join(str(port) for port in occupied)
    print(f"MedLumina could not start. Local ports in use: {ports}.", file=sys.stderr)
    sys.exit(1)
PYTHON
case "$status" in
  0) ;;
  10) exit 0 ;;
  *) exit "$status" ;;
esac

[[ -f "$frontend/.next/BUILD_ID" ]] || { printf '%s\n' 'Run npm run build in the frontend checkout first.' >&2; exit 1; }
command -v node >/dev/null || { printf '%s\n' 'Node.js 22 must be on PATH.' >&2; exit 1; }
if [[ ! -s "$state/token" ]]; then
  (set -o noclobber; "$python" -c 'import secrets; print(secrets.token_urlsafe(48))' > "$state/token")
fi
MEDLUMINA_PRIVATE_TOKEN="$(cat "$state/token")"
export MEDLUMINA_PRIVATE_TOKEN
export PYTHONPATH="$frontend:$workspace"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 NEXT_TELEMETRY_DISABLED=1

cd "$frontend"
"$python" -m uvicorn backend.live.service:app --host 127.0.0.1 --port 8090 --no-access-log 9>&- &
backend_pid=$!
node node_modules/next/dist/bin/next start --hostname 127.0.0.1 --port 3000 9>&- &
frontend_pid=$!
cleanup() {
  kill "$backend_pid" "$frontend_pid" 2>/dev/null || true
  wait "$backend_pid" "$frontend_pid" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
wait -n "$backend_pid" "$frontend_pid"
