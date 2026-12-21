#!/usr/bin/env bash
# Daily live run for the OCI Always Free VM.
# Builds both briefs with the hosted Kaggle LLM, then opens a dated review PR.
# Does not push to master. A human merges before datahunter.shreyasl.work updates.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ -f .venv/bin/activate ]]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
fi

PYTHON="${PYTHON:-python3}"
if [[ -x .venv/bin/python ]]; then
  PYTHON=".venv/bin/python"
fi

export DATAHUNTER_LLM_BASE_URL="${DATAHUNTER_LLM_BASE_URL:-https://rasping-retry-caboose.ngrok-free.dev/v1}"
export DATAHUNTER_LLM_MODEL="${DATAHUNTER_LLM_MODEL:-kaggle-llm}"

RUN_DATE="${RUN_DATE:-$(TZ=Asia/Kolkata date +%F)}"

"$PYTHON" -m engine.publish --date "$RUN_DATE" "$@"
