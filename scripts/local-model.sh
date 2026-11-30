#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
cache=runtime/inference
mkdir -p "$cache"
verify() {
    python3 - "$1" "$2" <<'PY'
import hashlib,sys
from pathlib import Path
p=Path(sys.argv[1])
raise SystemExit(0 if p.is_file() and hashlib.file_digest(p.open('rb'),'sha256').hexdigest()==sys.argv[2] else 1)
PY
}
fetch() {
  if ! verify "$1" "$2"; then
    curl --fail --location --retry 2 --connect-timeout 15 "$3" --output "$1.partial"
    verify "$1.partial" "$2"
    mv "$1.partial" "$1"
  fi
}
weights="$cache/travel.gguf"
fetch "$weights" 74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db 'https://modelscope.cn/models/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/master/qwen2.5-0.5b-instruct-q4_k_m.gguf'
if [[ -n "${LLAMA_SERVER:-}" ]]; then
   server="$LLAMA_SERVER"
elif [[ "$(uname -s)-$(uname -m)" == "Darwin-arm64" ]]; then
   archive="$cache/inference-b7076.zip"
   fetch "$archive" 86e23ea675239c52a46bd84c4062b98194173bf903c35f7184d30e6c7901ea0d 'https://github.com/ggml-org/llama.cpp/releases/download/b7076/llama-b7076-bin-macos-arm64.zip'
   unzip -oq "$archive" -d "$cache/bin"
   server="$cache/bin/build/bin/llama-server"
else
   echo '请将 LLAMA_SERVER 设为本机已安装的 llama.cpp b7076 llama-server 可执行文件路径。'
   exit 1
fi
exec "$server" -m "$weights" --alias qwen-local --host 127.0.0.1 --port 8099 -c 4096 -np 1 -t 4
