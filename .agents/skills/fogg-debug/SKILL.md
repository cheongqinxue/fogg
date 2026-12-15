---
name: fogg-debug
description: Start and verify FOGG's local debug stack, including the Svelte web UI, the FastAPI agent with reload, and the Docker services. Use when asked to spin up FOGG in debug mode.
---

# Start FOGG in debug mode

Work from the FOGG repository root. Check `docker compose ps` and the configured local ports first. Reuse healthy instances belonging to this checkout. If a port is occupied by another project or the containerized FOGG agent, identify the conflict before changing the running processes.

1. Start the standalone provider gateway with `./gateway/start.sh --no-recreate`. It runs in its own Compose project and reuses the persistent quota volume. If the gateway is uninitialized, report the missing setup. Initialization with `--init` is a separate, explicit first-time action.
2. Start Ollama, Redis, Postgres, and Phoenix with `./scripts/compose-up.sh debug-agent -d --wait`.
3. Run `./scripts/run-agent-debug.sh` from the root in a separate persistent terminal session. This starts the host agent with reload and the debug environment.
4. Run `npm run dev -- --host 127.0.0.1 --strictPort` from `frontend/svelte/` in another persistent terminal session. Vite can start while Docker is coming up.

Use the configured ports. Defaults are web UI `8081` (`FRONTEND_WEB_PORT_DEBUG`), host agent `18080` (`AGENT_INTERNAL_PORT`), Phoenix `16006` (`COMPOSE_PORT_PHOENIX`), and gateway `18084` (`GATEWAY_PORT` in `.data/gateway/service.env`). The frontend proxy uses `AGENT_API_BASE_URL`. Read only the configuration needed for startup and keep `.env` secrets out of output.

Before reporting readiness, check `docker compose ps`, the gateway's `/healthz` at the address printed by its launcher, the agent's `/v1/health`, the web UI and its `/api/v1/health` proxy, and the Phoenix UI. Allow a short startup grace period. If a check fails, inspect that service's startup output and resolve routine issues within scope. Preserve volumes and local data, including on a migration mismatch. Use health checks that do not send chat messages or invoke providers.

Leave the services running. Report the verified local URLs and any service that could not start.
