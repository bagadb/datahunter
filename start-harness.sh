#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
fi
.venv/bin/pip install -q -r requirements.txt flask
export DATAHUNTER_HTTP_PROFILE=local
export DATAHUNTER_LLM_PROVIDER="${DATAHUNTER_LLM_PROVIDER:-lmstudio}"
export DATAHUNTER_LLM_BASE_URL="${DATAHUNTER_LLM_BASE_URL:-http://localhost:1234/v1}"
export DATAHUNTER_LLM_MODEL="${DATAHUNTER_LLM_MODEL:-gemma-4-12b-it-uncensored-heretic}"
PORT="${DATAHUNTER_HARNESS_PORT:-8787}"
echo "Data Hunter Harness on http://127.0.0.1:${PORT} and LAN port ${PORT}"
exec .venv/bin/python -m harness --host 0.0.0.0 --port "$PORT"
