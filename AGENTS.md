# FOGG — agent orientation

Read this file first for repo layout, entrypoints, and where human-facing docs live.

**Last updated:** 2026-11-29

**Last Python review:** 2026-11-09 — agent `master/` layout store, thread routes, chat/SSE, Postgres checkpoints.

## What this repo is

FOGG is a travel-agent project.

| Area | Path | Status |
|------|------|--------|
| **Functionality modules** | `agent/src/gmaps/`, `agent/src/layout/`, `agent/src/web_search_tool/` | Google Maps, layout, and multi-provider web search functionality used by the agent |
| **Database backend** | `agent/src/backend/` | Shared async Postgres pool, SQL migrations, account-scoped persistence, and retrieval contracts |
| **Memory recall** | `agent/src/backend/memory/` | Engine-independent recall contract; turn-local presentation in `master/context.py` — see [`docs/memory-context.md`](docs/memory-context.md) |
| **Ideas** | `agent/src/ideas/` | Account-owned capture inbox, quarantine checks, background enrichment, and replaceable queue adapter; new captures atomically append timeline notifications |
| **Frontend** | `frontend/svelte/` | SvelteKit browser app for phone and desktop web; chat/SSE, local layout sync, and OSM map — see [`frontend/svelte/README.md`](frontend/svelte/README.md) |
| **Shared presentation** | `frontend/shared/` | Common assets and presentation resources for the web UI and browser extensions; owned by `fogg-ui` |
| **Agent** | `agent/` | LangGraph ReAct harness — see [`agent/README.md`](agent/README.md) |

## Client platform plan (browser first)

The product UI targets **mobile and desktop browsers**. Users may open it in Safari, Chrome, or an equivalent browser; native app packaging is not currently required.

**Frontend:** SvelteKit in `frontend/svelte/`, built as a static client-rendered SPA with SSR disabled; the agent API remains a separate service.

**Presentation ownership:** `fogg-ui` owns the shared visual design of chat, notifications, and the mascot. `fogg-ui` and `fogg-extensions` coordinate directly on shared contracts and consumer changes. Keep common assets and reusable presentation resources in `frontend/shared/`, organized by purpose, and consume that canonical source from both clients. Host-specific sizing, layout, and platform adapters may differ; do not duplicate or independently redesign the shared visuals. The main agent orchestrates backend work and delegates UI implementation to `fogg-ui`.

**Background message updates:** Active clients poll the existing message-history APIs every five seconds. Pause polling for hidden pages, closed extension chats, signed-out sessions, and disposed clients; refresh on activation. Merge messages by their stable IDs and preserve local streaming state. Agent-response SSE remains separate. Do not add subscription endpoints or broadcast infrastructure for background updates.

**Maps:** use OSM tiles and browser map layers. Route/place **data** comes from our **backend** (GeoJSON / polylines), not map tiles from `gmaps`. A Google basemap can be added later with browser-restricted keys; these are separate from server-side `GOOGLE_MAPS_API_KEY`.

**Backend auth (later):** users authenticate to **our API** (e.g. JWT); Google keys stay on the server for Places/Routes/Geocode. Browser may use a **referrer-restricted** Maps key only if we embed Google map widgets.

### Gotchas (avoid hidden debt)

- Keep browser UI interactions local and avoid repainting the map while the user types.
- **Do not** put server `GOOGLE_MAPS_API_KEY` in browser code for REST calls — call our backend.
- Native app packaging is a separate future decision; do not constrain the browser implementation around speculative cross-platform UI reuse.

### Dev bootstrap (`setup.sh`)

From repo root, **one-time** (or after deleting `.tools/`):

```bash
./setup.sh
source .tools/env.sh
```

Installs **project-local** `uv` and managed **Python** under `.tools/` — does not change `~/.bashrc` or rely on system Python/uv. Requires **git** and **curl** on the host. Re-run safely. Also installs **gitleaks** (`.tools/gitleaks/`) and runs **`pre-commit install`** so commits run Ruff + secret scanning. The Svelte frontend separately requires Node.js 20+ and npm.

**Pre-commit:** config in `.pre-commit-config.yaml`; gitleaks uses `scripts/gitleaks-staged.sh` and `.gitleaks.toml`. Manual: `uv run pre-commit run --all-files`.

### Frontend commands

Browser app, from repo root:

```bash
cd frontend/svelte
npm install
npm run dev
npm run check
npm run build
```

The Svelte app requires Node.js 20+ and npm.

The app reads `AGENT_API_BASE_URL`, `AGENT_USER_ID`, and frontend port values from the root `.env`; see [`frontend/svelte/README.md`](frontend/svelte/README.md). Svelte source is under `frontend/svelte/src/`: `lib/agent.ts` (chat/SSE and API), `lib/layout.ts` (local document and hash), `components/ChatPanel.svelte`, and `components/MapView.svelte`.

## Backend packages

| Path | Import | Purpose |
|------|--------|---------|
| `agent/src/gmaps/` | `gmaps` | Google Maps client functionality module |
| `agent/src/gmaps/requests/` | `gmaps.requests` | `GoogleMapRequest[T]` subclasses — `call()`, `check_quota()` |
| `agent/src/gmaps/quota/` | `gmaps.quota` | Usage store (Redis/SQLite), free-tier caps |
| `agent/src/backend/` | `backend` | Postgres migrations and async profile storage. Run `uv run python -m backend.migrate` to apply migrations explicitly. |
| `agent/src/backend/messages/` | `backend.messages` | Shared full-message archive and replay, reusable inside feature transactions; notifications and chat use the same history. |
| `agent/src/backend/retrieval/` | `backend.retrieval` | Account-scoped hybrid BM25 + pgvector indexes, configurable Sentence Transformers embeddings, and stable async `add_point`, `remove_point`, `search` API. |
| `agent/src/ideas/` | `ideas` | Capture schemas, quarantine checks, enrichment workflow, and the Postgres queue adapter. |

**Call pattern:** construct a request (e.g. `PlacesTextSearchRequest(...)`), then `await req.call()`. Quota: `await req.check_quota()` → `QuotaBalance(used, balance)`.

**Benchmarks:** `uv run python -m benchmarks` or `uv run pytest benchmarks/ -m benchmark`.

## Tests

| Path | Covers |
|------|--------|
| `agent/tests/test_requests.py` | Google Maps requests, cache, quota, retry, request settings |
| `agent/tests/test_agent_api.py`, `test_agent_checkpoint.py` | Agent HTTP API, streaming/checkpoint behavior |
| `agent/tests/test_client_context.py`, `test_message_history.py` | Client context and checkpoint-backed transcript history |
| `agent/tests/test_layout_hash.py`, `test_layout_sync.py`, `test_map_set_viewport.py` | Layout hashing/sync and map viewport tool behavior |
| `agent/tests/test_dev_reset.py` | Development reset behavior |
| `agent/tests/test_database.py` | Postgres baseline bootstrap and profile persistence |
| `agent/tests/test_ideas.py`, `test_ideas_api.py` | Ideas quarantine checks, worker behavior, extension capture API |

Run unit tests: `uv run pytest -m unit` (same as pre-commit). Integration: `uv run pytest -m integration`. Benchmarks: `uv run pytest benchmarks/ -m benchmark`.

## Configuration

- `.env-template` — env vars by module namespace (`GMAPS_QUOTA_*`, `GMAPS_CACHE_*`, `GMAPS_REQUESTS_BASE_*`)
- `pyproject.toml` — hatchling wheel (`gmaps`), pytest markers

## API design decisions

Before implementing a new HTTP endpoint, discuss it with the user and agree on the approach. Explain what the caller needs, which existing endpoints could be reused or extended, and why a separate route may be warranted. Include any differences in authentication, permissions, or client impact that affect the decision. Inspect the existing API and propose the contract first. Wait for agreement before implementing it or delegating implementation.

## Human docs

| Path | Audience |
|------|----------|
| [`docs/agent-api.md`](docs/agent-api.md) | Agent HTTP **v1** — `/chat`, SSE stream events |
| [`docs/logging.md`](docs/logging.md) | Central JSONL logging levels, audit events, rotation, and lnav |
| [`extensions/README.md`](extensions/README.md) | Browser extension capture contract and user journey |
| [`docs/gmaps-client.md`](docs/gmaps-client.md) | Integrators using `gmaps` |
| [`docs/google-maps-pricing.md`](docs/google-maps-pricing.md) | Pricing matrix for Google Maps endpoints used by FOGG |
| [`docs/domain/domain-model.md`](docs/domain/domain-model.md) | User, trip, itinerary, geography, and conversation concepts |
| [`agent/src/backend/migrations/`](agent/src/backend/migrations/) | Executable Postgres schema |
| [`docs/domain/geospatial.md`](docs/domain/geospatial.md) | PostGIS geom, event impact queries |
| [`docs/latency-optimization.md`](docs/latency-optimization.md) | Latency UX, baselines, system perf test matrix |

Use **Postman** (Google Maps Platform workspace) for API exploration — not checked into this repo.

## Cursor / review

- **Collaboration:** `.cursor/rules/collaboration.mdc`
- **Commits:** `.cursor/rules/git-commits.mdc` (Conventional Commits)
- **Python review:** `.cursor/skills/python-code-review/SKILL.md` — update **this file** when layout or entrypoints change; report findings in the review reply

## Agents directory

[`agent/`](agent/README.md) — LangGraph ReAct harness (`master` package at `agent/src/master/`). From **repo root**: `uv sync`; optional `cp agent/.env-template agent/.env`; `uv run uvicorn api.app:app` (or `./scripts/run-agent-debug.sh`). API contract: [`docs/agent-api.md`](docs/agent-api.md). Package map (under `agent/src/master/`):

| Module | Role |
|--------|------|
| `master/routes/` | `/v1` health and user-scoped chat, SSE, messages, and layout; `chat_handlers.py` and `chat_messages.py` split chat orchestration/history routes |
| `master/agent.py`, `master/graph_utils/` | `create_agent` + lazy `get_graph()`; graph state, nodes, and tools |
| `utils/` | Shared database URL, environment loading, and request-scoped context helpers |
| `layout/` | Independent layout store, sync, and map viewport functionality |
| `gmaps/` | Google Maps client package (import name: `gmaps`) |
| `web_search_tool/` | Tavily, Exa, and Firecrawl adapters behind the `web_search` and `web_extract` tools |
| `api/app.py`, `api/main.py`, `api/routes/`, `api/messages/` | FastAPI service/lifespan, Uvicorn entrypoints, HTTP routes, and transcript endpoint handling |
| `api/dev_reset.py` | Development-only data reset behavior |
| `master/layout/` | Postgres layout rows, models, hashing/sync rules, client context, and `map_set_viewport` tool implementation (`_tool.py`) |
| `master/messages/history.py` | Checkpoint-backed transcript history for the client |
| `utils/checkpointing.py` | `AsyncPostgresSaver` checkpointer |

LangGraph Studio: `cd agent && uv run langgraph dev` (needs Postgres URL like uvicorn).

### Docker (Redis + Postgres + Ollama + Phoenix + agent service)

Both `full` and `debug-agent` profiles include local Phoenix tracing, available at
`http://127.0.0.1:16006` by default (`COMPOSE_PORT_PHOENIX`). Trace data persists
in the `phoenix_data` volume. The agent exports LangGraph spans using
`utils/tracing.py`; see the [agent README](agent/README.md#local-phoenix-traces)
for settings and how to disable tracing.

From **repo root**: `./scripts/compose-up.sh full --build` (or **`debug-agent`** + **`scripts/run-agent-debug.sh`** for host agent with reload; **`--list-profiles`**). **Ollama** uses **`gpus: all`** (needs [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html)) — comment that line out for CPU-only. Published host ports default to **16379** (Redis), **15432** (Postgres), **11434** (Ollama), and **18080** (agent) — override with **`COMPOSE_PORT_*`** in root **`.env`** (see [`.env-template`](.env-template)). The Svelte dev server reads **`FRONTEND_WEB_PORT_DEBUG`** and **`AGENT_API_BASE_URL`** from root **`.env`**. The agent container gets **`COMPOSE_AGENT_OPENAI_BASE_URL`** (default **`http://ollama:11434/v1`**) mapped to **`OPENAI_BASE_URL`**, so host **`.env`** `OPENAI_BASE_URL` does not break Docker. For host-only Ollama: **`COMPOSE_AGENT_OPENAI_BASE_URL=http://host.docker.internal:11434/v1`**. Local agent (no Docker): `127.0.0.1:11434`.


### Python package conventions

- Use `account_id` for the FOGG account UUID throughout the application. External identity subjects stay in the identity layer. Use `thread_id` at the LangGraph checkpoint boundary or for an actual conversation thread.
- Until the first runnable release, update `agent/src/backend/migrations/0001_baseline.sql` directly. Start adding versioned schema changes after release.

- Name files by their role inside the owning package: use `gmaps/tools.py`, `layout/tools.py`, and `layout/sse.py`. The package path already identifies the module, so do not repeat the package name in filenames. Agent packages may use `tools.py` to assemble functionality-module tools and define agent-specific tools.
- Keep each functionality tool's Pydantic input schema beside its function in that module's `tools.py`. Name schemas `<ToolFunctionPascalCase>Input`. Put shared tool base classes and serialization helpers in `utils/`.
- Put Pydantic data models in a package-local `_models.py`. Re-export public models and other names used across package boundaries from the owning package's `__init__.py`, and import those public names from the package root.
- Keep provider selection behind the agent-facing tool schema. Search provider adapters return normalized results and must not expose provider-specific inputs to the model.
- Keep SSE formatting and handling in `<package>/sse.py` when a functionality package needs it.
- Keep imports flowing from shared utilities or laterally between functionality modules; do not make functionality modules depend on agent packages.
- Package `__init__.py` files only re-export public names through `__all__`; keep implementation and other logic in regular modules.
- Configure Python, FastAPI, and Uvicorn logging centrally through `utils/logging_config.py`. Agent log output is one rotated JSONL stream at `.data/logs/agent.jsonl`; do not add module-specific log files or log request bodies/secrets.

### Authorization at data boundaries

- Persist complete LangChain message payloads in `agent_chat_messages`; use `backend.messages` public write/replay functions. Preserve IDs, tool pairs, content blocks, and notification metadata. UI history and notifications share this ordered archive; LangGraph checkpoints additionally store execution state.
- Use `ContextVar` universally to propagate request-scoped credentials (`utils.authorization`). Set credentials at HTTP admission and reset context at request completion; intermediate logic and repository/helper signatures must not accept or forward headers, tokens, or credential objects. Storage boundaries read credentials from context. Never put credentials in model inputs, tool schemas, checkpoints, traces, or logs.
- Protected retrieval and persistence boundaries resolve and verify credentials immediately before reading or writing account-owned data. Derive the account scope from verified credentials; never trust an account ID from a tool call or business payload.
- Business data models such as `RetrievalPoint` are identity agnostic. SQL helpers such as `upsert_document` require credentials from context and insert the verified account scope internally. Apply the same ownership predicate to reads, updates, and deletes.
- Keep transport admission checks (including cookie Origin checks) at HTTP entry. Boundary checks complement those checks. Preserve web-cookie and extension-token verification rules.
- Background workers have no live user request: use an explicit trusted job authority, bound to the persisted account-owned job; do not invent bearer tokens or reuse expired request context. Authentication/session tables are bootstrap infrastructure and must remain accessible to the identity verifier without recursive authorization.
- Profile, Ideas inbox, itinerary summaries, layout, transcript, tool preferences, and provider credential repositories derive account scope from `utils.authorization`; their feature APIs take no account ID. Keep account IDs only in storage records, transport path compatibility checks, authentication bootstrap, explicit maintenance/jobs, and LangGraph checkpoint partitioning. Chat orchestration takes only the chat request; `checkpoint_thread_id()` verifies credentials from context to select its partition. Explicit target lookup is confined to guarded development maintenance. The account context used for logging is metadata, never authorization.
