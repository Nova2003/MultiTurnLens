#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
test -x .venv/bin/python && test -f frontend/dist/index.html || { echo '请先运行 ./scripts/setup.sh'; exit 1; }
exec .venv/bin/python -m uvicorn backend.app:app --workers 1 --host 127.0.0.1 --port "${MULTITURNLENS_PORT:-${AGENTLENS_PORT:-8765}}"
