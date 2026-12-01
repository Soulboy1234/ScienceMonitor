#!/usr/bin/env bash

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="$ROOT/.venv/bin/python"

if [[ ! -x "$PYTHON_BIN" ]]; then
  echo "Local Python environment not found: $PYTHON_BIN" >&2
  echo "Create it first with: ./scripts/bootstrap_local_env.sh (or PYTHON=/path/to/python3.12 ./scripts/bootstrap_local_env.sh)" >&2
  exit 1
fi

export VIRTUAL_ENV="$ROOT/.venv"
export PATH="$ROOT/.venv/bin:$PATH"
export PYTHONNOUSERSITE=1
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$ROOT/tmp/playwright-browsers}"

exec "$PYTHON_BIN" "$ROOT/science_monitor.py" "$@"
