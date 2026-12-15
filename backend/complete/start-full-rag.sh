#!/usr/bin/env bash
set -euo pipefail
umask 077

checkout="$(cd "$(dirname -- "$0")/../.." && pwd)"
workspace="$(dirname -- "$checkout")"
state="$checkout/.runtime"
original_rag="$workspace/MedLumina_Original_RAG_Integration"
model_python="$workspace/.venv/bin/python"
rag_python="$original_rag/.venv/bin/python"
complete_assets="/home/coder/.local/share/medlumina-complete"
complete_deps="$complete_assets/deps"
mkdir -p -m 700 "$state" "$state/deps"
chmod 700 "$state" "$state/deps"

export PATH="/home/coder/.local/medlumina-node/bin:$PATH"
export MEDLUMINA_FULL_RAG=1 MEDLUMINA_COMBINED=1 MEDLUMINA_LOCAL_QA=0 COOKIE_SECURE=true
export NEXT_PUBLIC_MEDLUMINA_FULL_RAG=1 NEXT_TELEMETRY_DISABLED=1
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_IMPLICIT_TOKEN=1 ANONYMIZED_TELEMETRY=False
export SESSION_DB_PATH="$state/sessions.sqlite3" PRIVATE_STORE_DIR="$state/visits"
export CHROMA_PERSIST_DIR="$state/chroma" HF_HOME="$original_rag/.runtime/huggingface"
export MEDLUMINA_REQUIRE_KEY_ENV=1
if [[ -z "${VSCODE_PROXY_URI:-}" ]]; then
  export VSCODE_PROXY_URI='https://midl.comsats.edu.pk/student03/proxy/{{port}}/'
fi
export NEXT_PUBLIC_MEDLUMINA_PREVIEW_PATH="$(node -e 'const u = new URL(process.env.VSCODE_PROXY_URI.replace("{{port}}", "3004")); process.stdout.write(u.pathname.replace(/\/$/, ""))')"
export AUTH_COOKIE_PATH="$NEXT_PUBLIC_MEDLUMINA_PREVIEW_PATH/"

if [[ -x "$complete_assets/ocr/root/usr/bin/tesseract" ]]; then
  export MEDLUMINA_TESSERACT="$complete_assets/ocr/root/usr/bin/tesseract"
  export MEDLUMINA_TESSERACT_LIB="$complete_assets/ocr/root/usr/lib/x86_64-linux-gnu"
  export MEDLUMINA_TESSDATA="$complete_assets/ocr/root/usr/share/tesseract-ocr/5/tessdata"
fi

if [[ ! -s "$state/model-token" ]]; then
  (set -o noclobber; "$model_python" -c 'import secrets; print(secrets.token_urlsafe(48))' > "$state/model-token")
fi
if [[ ! -s "$state/data-key" ]]; then
  (set -o noclobber; "$model_python" -c 'import base64,secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())' > "$state/data-key")
fi
chmod 600 "$state/model-token" "$state/data-key"
export MEDLUMINA_PRIVATE_TOKEN="$(< "$state/model-token")"
export MEDLUMINA_DATA_KEY="$(< "$state/data-key")"
unset MEDLUMINA_API_URL
if [[ "${MEDLUMINA_APPROVED_HOSTED_PROCESSING:-}" != 1 ]]; then
  export GEMINI_API_KEY= MEDGEMMA_API_URL= MEDGEMMA_API_TOKEN=
fi

cd "$checkout"
case "${1:-}" in
  model)
    export PYTHONPATH="$complete_deps:$checkout:$checkout/backend/module4:$workspace"
    unset GEMINI_API_KEY MEDGEMMA_API_URL MEDGEMMA_API_TOKEN
    exec "$model_python" -m uvicorn backend.complete.service:app --host 127.0.0.1 --port 8092 --no-access-log
    ;;
  workspace|test)
    # The private PDF parser wheels are Python 3 compatible. Avoid putting
    # the model environment's other packages on the RAG interpreter's path.
    for package in pypdf pypdfium2 pypdfium2_raw pypdfium2_cfg; do
      if [[ -e "$complete_deps/$package" && ! -e "$state/deps/$package" ]]; then
        ln -s "$complete_deps/$package" "$state/deps/$package"
      fi
    done
    export PYTHONPATH="$state/deps:$checkout:$checkout/backend/module4"
    export CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=2 MKL_NUM_THREADS=2
    if [[ "$1" == test ]]; then
      exec "$rag_python" backend/complete/test_live_workflow.py
    fi
    exec "$rag_python" -m uvicorn backend.complete.workspace_service:app --host 127.0.0.1 --port 8004 --no-access-log
    ;;
  build) exec node node_modules/next/dist/bin/next build --webpack ;;
  frontend) exec node backend/complete/preview.cjs ;;
  *) printf '%s\n' 'Usage: start-full-rag.sh workspace | model | build | frontend | test' >&2; exit 2 ;;
esac
