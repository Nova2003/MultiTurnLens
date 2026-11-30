#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
if [[ ! -x .venv/bin/python || ! -f frontend/dist/index.html ]]; then
    echo "请先在这个仓库运行 ./scripts/setup.sh 安装工作台。"
    exit 1
fi
exec .venv/bin/python scripts/zrok_site.py
