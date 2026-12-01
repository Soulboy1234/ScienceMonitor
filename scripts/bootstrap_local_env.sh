#!/usr/bin/env bash

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="$ROOT/.venv"
PYTHON_BIN="${PYTHON:-}"
REQUIREMENTS_FILE="$ROOT/scripts/requirements/requirements-local.txt"

supports_required_python() {
  "$1" - <<'PY' >/dev/null 2>&1
import sys
# config-ui imports cgi, which was removed in Python 3.13.
raise SystemExit(0 if (3, 10) <= sys.version_info < (3, 13) else 1)
PY
}

if [[ -n "$PYTHON_BIN" ]]; then
  if ! supports_required_python "$PYTHON_BIN"; then
    echo "PYTHON must point to a working Python 3.10–3.12 interpreter (recommended: 3.12)." >&2
    exit 1
  fi
else
  for candidate in "$ROOT/data/runtime/python312/bin/python3" "$VENV_DIR/bin/python" python3; do
    if supports_required_python "$candidate"; then
      PYTHON_BIN="$candidate"
      break
    fi
  done
fi

if [[ -z "$PYTHON_BIN" ]]; then
  echo "No compatible Python found. Use PYTHON=/path/to/python3.12 ./scripts/bootstrap_local_env.sh" >&2
  exit 1
fi

# Reuse a valid environment, including when it supplied PYTHON_BIN itself.
# Never overwrite a copied/broken environment or install into a system prefix.
if [[ -e "$VENV_DIR" || -L "$VENV_DIR" ]]; then
  if [[ -L "$VENV_DIR" ]] || ! supports_required_python "$VENV_DIR/bin/python" || \
    ! "$VENV_DIR/bin/python" - "$VENV_DIR" <<'PY'
import sys
from pathlib import Path
raise SystemExit(0 if Path(sys.prefix).resolve() == Path(sys.argv[1]).resolve()
                 and sys.prefix != sys.base_prefix else 1)
PY
  then
    echo "Existing .venv is not a usable project environment. Back it up or move it aside before retrying." >&2
    exit 1
  fi
else
  "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

export VIRTUAL_ENV="$VENV_DIR"
export PYTHONNOUSERSITE=1
export PIP_REQUIRE_VIRTUALENV=true
export PIP_CACHE_DIR="$ROOT/tmp/pip-cache"
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$ROOT/tmp/playwright-browsers}"

"$VENV_DIR/bin/python" -m pip install --upgrade pip
"$VENV_DIR/bin/python" -m pip install -r "$REQUIREMENTS_FILE"

# Use project wrappers without installing or altering system PDF tools.
for tool in pdftotext pdfinfo pdftoppm; do
  target="$VENV_DIR/bin/$tool"
  rm -f "$target"
  cat >"$target" <<WRAPPER
#!/usr/bin/env bash
exec "$VENV_DIR/bin/python" "$ROOT/scripts/${tool}_wrapper.py" "\$@"
WRAPPER
  chmod +x "$target"
done

# Fail visibly if the browser could not be installed; do not report a ready UI.
"$VENV_DIR/bin/python" -m playwright install chromium

echo "Local environment is ready at: $VENV_DIR"
echo "Project interpreter: $VENV_DIR/bin/python"
echo "Playwright browsers: $PLAYWRIGHT_BROWSERS_PATH"
