#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ ! -f frontend/dist/index.html ]]; then
  echo "源码版请先按 README 运行 ./scripts/setup.sh。GitHub Releases 中的 MultiTurnLens 下载包已包含网页。"
  exit 1
fi
if [[ ! -x .venv/bin/python ]]; then
  for interpreter in python3.14 python3.13 python3; do
    if command -v "$interpreter" >/dev/null && "$interpreter" -c 'import sys; sys.exit(sys.version_info[:2] not in ((3,13),(3,14)))'; then
      "$interpreter" -m venv .venv
      break
    fi
  done
fi
[[ -x .venv/bin/python ]] || { echo "请先安装 Python 3.13 或 3.14，再运行本文件。"; exit 1; }
if ! cmp -s requirements.lock .venv/multiturnlens-requirements.lock; then
  .venv/bin/python -m pip install -r requirements.lock
  .venv/bin/python -m pip check
  cp requirements.lock .venv/multiturnlens-requirements.lock
fi
echo "启动后请用浏览器打开 http://127.0.0.1:${MULTITURNLENS_PORT:-${AGENTLENS_PORT:-8765}}/ ，在本窗口按 Control+C 停止。"
exec ./scripts/start.sh
