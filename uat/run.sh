#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UAT_ROOT="$REPO_ROOT/uat"

if [[ ! -x "$UAT_ROOT/node_modules/.bin/playwright" ]]; then
  echo "Playwright is not installed. Run ./uat/install.sh first." >&2
  exit 2
fi

if [[ $# -lt 1 ]]; then
  echo "Usage: ./uat/run.sh tests/<area>/<scenario>.md [Playwright options]" >&2
  exit 2
fi

exec python3 "$UAT_ROOT/scripts/run-isolated.py" "$@"
