#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -c 'import sys; assert sys.version_info >= (3,13), "请使用 Python 3.13 或 3.14"'
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m pip check
.venv/bin/python benchmarks/setup_tau.py
(cd frontend && npm ci --no-audit --no-fund && npm run build)
