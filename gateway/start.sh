#!/usr/bin/env bash
# Start only the standalone gateway and its existing quota Redis.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"
env_file=".data/gateway/service.env"
volume="fogg-gateway_quota_data"
network="fogg-provider-gateway"

if [[ "${1:-}" == "--init" ]]; then
  shift
  mkdir -p .data/gateway
  if [[ ! -f "$env_file" ]]; then
    (
      umask 077
      set -C
      {
        printf 'GATEWAY_SERVICE_TOKEN=%s\n' "$(openssl rand -hex 32)"
        printf 'GATEWAY_QUOTA_SECRET=%s\n' "$(openssl rand -hex 32)"
      } > "$env_file"
    )
  fi
  docker volume inspect "$volume" >/dev/null 2>&1 || docker volume create "$volume" >/dev/null
fi

if [[ ! -f "$env_file" ]] || ! docker volume inspect "$volume" >/dev/null 2>&1; then
  echo "The gateway secrets or quota volume are missing. Use ./gateway/start.sh --init only for initial setup." >&2
  exit 1
fi
docker network inspect "$network" >/dev/null 2>&1 || docker network create "$network" >/dev/null
compose=(docker compose --project-name fogg-gateway --env-file "$env_file" -f gateway/compose.yaml)
"${compose[@]}" up -d --wait "$@" gateway
address="$("${compose[@]}" port gateway 8080)"
curl -fsS --noproxy '*' --connect-timeout 1 --max-time 2 --retry 10 --retry-delay 1 \
  --retry-connrefused --retry-max-time 15 "http://$address/healthz" >/dev/null
printf 'Provider gateway healthy at http://%s/healthz\n' "$address"
