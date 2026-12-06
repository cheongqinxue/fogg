#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UAT_ROOT="$REPO_ROOT/uat"

node_major="$(node -p 'Number(process.versions.node.split(".")[0])')"
if (( node_major < 20 )); then
  echo "UAT requires Node.js 20 or newer (found $(node --version))." >&2
  exit 2
fi

cd "$UAT_ROOT"
npm ci
npx playwright install chromium
