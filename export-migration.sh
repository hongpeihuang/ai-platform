#!/usr/bin/env bash
# 导出企业 AI 工作台绿色迁移包（zip）；需要 Python 3.15+
# 用法：bash export-migration.sh [--exclude-secrets] [--output 路径]
set -euo pipefail
cd "$(dirname "$0")"

if command -v python3.15 >/dev/null 2>&1; then
  PYTHON_BIN="python3.15"
elif command -v python3 >/dev/null 2>&1; then
  PYTHON_BIN="python3"
elif command -v python >/dev/null 2>&1; then
  PYTHON_BIN="python"
else
  echo "未找到 Python 3.15+。请安装 Python 3.15.3。" >&2
  exit 1
fi

exec "$PYTHON_BIN" scripts/migrate.py export "$@"
