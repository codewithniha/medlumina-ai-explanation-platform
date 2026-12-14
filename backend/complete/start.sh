#!/usr/bin/env bash
set -euo pipefail
umask 077

checkout="$(cd -- "$(dirname -- "$0")/../.." && pwd)"
workspace="$(dirname -- "$checkout")"
state="${MEDLUMINA_COMPLETE_STATE:-$HOME/.local/share/medlumina-complete}"
mkdir -p "$state/state"
python="$workspace/.venv/bin/python"
export PYTHONPATH="$state/rag/deps:$state/deps:$checkout:$checkout/backend/module4:$workspace"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 NEXT_TELEMETRY_DISABLED=1
if [[ -x "$state/ocr/root/usr/bin/tesseract" ]]; then
  export MEDLUMINA_TESSERACT="$state/ocr/root/usr/bin/tesseract"
  export MEDLUMINA_TESSERACT_LIB="$state/ocr/root/usr/lib/x86_64-linux-gnu"
  export MEDLUMINA_TESSDATA="$state/ocr/root/usr/share/tesseract-ocr/5/tessdata"
fi
export MEDLUMINA_E5_DIR="$state/rag/e5"
export MEDLUMINA_LLAMA="$state/rag/llama/llama-server"
export MEDLUMINA_ANSWER_MODEL="$state/rag/qwen.gguf"
export MEDLUMINA_LOCAL_QA=1 MEDLUMINA_COMBINED=1 COOKIE_SECURE=true
unset GEMINI_API_KEY MEDGEMMA_API_URL MEDLUMINA_API_URL
export SESSION_DB_PATH="$state/state/visits.sqlite3"
export PRIVATE_STORE_DIR="$state/state/visits"
export MEDLUMINA_REQUIRE_KEY_ENV=1
if [[ ! -s "$state/state/model-token" ]]; then
  (set -o noclobber; "$python" -c 'import secrets; print(secrets.token_urlsafe(48))' > "$state/state/model-token")
fi
if [[ ! -s "$state/state/data-key" ]]; then
  (set -o noclobber; "$python" -c 'import base64,secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())' > "$state/state/data-key")
fi
MEDLUMINA_PRIVATE_TOKEN="$(cat "$state/state/model-token")"
MEDLUMINA_DATA_KEY="$(cat "$state/state/data-key")"
export MEDLUMINA_PRIVATE_TOKEN MEDLUMINA_DATA_KEY
export NEXT_PUBLIC_MEDLUMINA_PREVIEW_PATH="$(node -e 'const u = new URL(process.env.VSCODE_PROXY_URI.replace("{{port}}","3002")); process.stdout.write(u.pathname.replace(/\/$/, ""))')"
export AUTH_COOKIE_PATH="$NEXT_PUBLIC_MEDLUMINA_PREVIEW_PATH/"

cd "$checkout"
case "${1:-}" in
  backend) exec "$python" -m uvicorn backend.complete.service:app --host 127.0.0.1 --port 8091 --no-access-log ;;
  build) exec npm run build ;;
  frontend) exec node backend/complete/preview.cjs ;;
  python) shift; exec "$python" "$@" ;;
  *) printf '%s\n' 'Usage: start.sh backend | build | frontend | python [arguments]' >&2; exit 2 ;;
esac
