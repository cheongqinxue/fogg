#!/usr/bin/env bash
# Load only the agent-facing token from the standalone gateway's local settings.
if [[ -z "${GATEWAY_SERVICE_TOKEN:-}" && -r .data/gateway/service.env ]]; then
  while IFS='=' read -r name value; do
    if [[ "$name" == GATEWAY_SERVICE_TOKEN ]]; then
      export GATEWAY_SERVICE_TOKEN="$value"
      break
    fi
  done < .data/gateway/service.env
fi
