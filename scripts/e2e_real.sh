#!/usr/bin/env bash
# E2E completo contra backend real (demo + real) con SQLite temporal y aislamiento de .env.
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
PY="${PYTHON:-$(command -v python3 || command -v python)}"
exec "$PY" "$RAIZ/scripts/e2e_local.py" "$@"
