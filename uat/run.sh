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

SCENARIO="$1"
shift
PREPARE_OPTIONS=()
if [[ "${1:-}" == "--overwrite-last" ]]; then
  PREPARE_OPTIONS+=("--overwrite-last")
  shift
fi
RUN_DIRECTORY="$(node "$UAT_ROOT/scripts/prepare-run.mjs" "$SCENARIO" "${PREPARE_OPTIONS[@]}")"
export UAT_RUN_DIR="$RUN_DIRECTORY"

if [[ "$SCENARIO" = /* ]]; then
  SCENARIO_PATH="$(realpath "$SCENARIO")"
elif [[ -f "$UAT_ROOT/$SCENARIO" ]]; then
  SCENARIO_PATH="$(realpath "$UAT_ROOT/$SCENARIO")"
else
  SCENARIO_PATH="$(realpath "$REPO_ROOT/$SCENARIO")"
fi
SCENARIO_RELATIVE="${SCENARIO_PATH#"$UAT_ROOT/tests/"}"
SCENARIO_RELATIVE="${SCENARIO_RELATIVE%.md}"
DRIVER="$UAT_ROOT/scripts/$SCENARIO_RELATIVE.spec.ts"

echo "UAT artifacts and YAML report: $RUN_DIRECTORY"
if [[ ! -f "$DRIVER" ]]; then
  if [[ "${1:-}" == "--prepare-only" ]]; then
    exit 0
  fi
  echo "No Playwright driver exists at ${DRIVER#"$REPO_ROOT/"}." >&2
  echo "The scenario folder and report were prepared; implement the driver outside uat/tests/." >&2
  exit 3
fi

if [[ "${1:-}" == "--prepare-only" ]]; then
  exit 0
fi

set +e
npm --prefix "$UAT_ROOT" test -- "${DRIVER#"$UAT_ROOT/"}" "$@"
PLAYWRIGHT_STATUS=$?
set -e

node "$UAT_ROOT/scripts/register-artifacts.mjs" "$RUN_DIRECTORY"
exit "$PLAYWRIGHT_STATUS"
