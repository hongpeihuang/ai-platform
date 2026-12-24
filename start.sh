#!/usr/bin/env bash
# 企业 AI 工作台一键启动（Linux / macOS）
# 需要 Python 3.15+（当前最新稳定版 3.15.3）
# 用法：bash start.sh [--no-browser] [--port 8000] [--host 0.0.0.0]
set -euo pipefail
cd "$(dirname "$0")"

if command -v python3.15 >/dev/null 2>&1; then
  PYTHON_BIN="python3.15"
elif command -v python3 >/dev/null 2>&1; then
  PYTHON_BIN="python3"
elif command -v python >/dev/null 2>&1; then
  PYTHON_BIN="python"
else
  echo "未找到 Python 3.15+。请安装 Python 3.15.3（Debian/Ubuntu 还需安装 python3.15-venv）。" >&2
  exit 1
fi

exec "$PYTHON_BIN" scripts/deploy.py start "$@"
