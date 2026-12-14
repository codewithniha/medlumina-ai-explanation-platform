#!/usr/bin/env bash
set -euo pipefail
umask 077

checkout="$(cd -- "$(dirname -- "$0")/../.." && pwd)"
state="${MEDLUMINA_COMPLETE_STATE:-$HOME/.local/share/medlumina-complete}"
rag="$state/rag"
python="$(dirname -- "$checkout")/.venv/bin/python"
mkdir -p "$rag/e5" "$rag/deps"
cd "$rag"

download() {
  local url="$1" path="$2" digest="$3" partial
  if [[ -f "$path" ]] && printf '%s  %s\n' "$digest" "$path" | sha256sum --check --status; then
    return
  fi
  partial="$(mktemp "$path.part.XXXXXX")"
  if curl -qfLSs --retry 2 --max-time 600 -o "$partial" "$url" &&
     printf '%s  %s\n' "$digest" "$partial" | sha256sum --check --status; then
    mv -- "$partial" "$path"
  else
    rm -f -- "$partial"
    printf 'Download or checksum verification failed for %s\n' "$path" >&2
    return 1
  fi
}

e5='https://huggingface.co/Xenova/multilingual-e5-small/resolve/761b726dd34fb83930e26aab4e9ac3899aa1fa78'
download "$e5/onnx/model_quantized.onnx?download=true" 'e5/model.onnx' 'f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193'
download "$e5/tokenizer.json" 'e5/tokenizer.json' '0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39'
download \
  'https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/91cad51170dc346986eccefdc2dd33a9da36ead9/qwen2.5-1.5b-instruct-q4_k_m.gguf?download=true' \
  'qwen.gguf' '6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e'
download \
  'https://github.com/ggml-org/llama.cpp/releases/download/b13269/llama-b13269-bin-ubuntu-x64.tar.gz' \
  'llama-b13269.tar.gz' 'b959b714177c61bd86e0bb227c930513e592ca2d27b84b35dbc81bf879e02bd4'

if [[ ! -x llama/llama-server ]]; then
  mkdir -p llama
  tar -xzf llama-b13269.tar.gz -C llama --strip-components=1
fi
ocr_gomp="$state/ocr/root/usr/lib/x86_64-linux-gnu/libgomp.so.1"
if [[ ! -e llama/libgomp.so.1 && -f "$ocr_gomp" ]]; then
  ln -s -- "$ocr_gomp" llama/libgomp.so.1
fi
LD_LIBRARY_PATH="$rag/llama" llama/llama-server --version
if ! PYTHONPATH="$rag/deps" "$python" -c 'import onnxruntime' >/dev/null 2>&1; then
  "$python" -m pip install --target "$rag/deps" --no-deps 'onnxruntime==1.32.0'
fi
