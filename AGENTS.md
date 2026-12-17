# FOGG — agent orientation

Read this file first for repo layout, entrypoints, and where human-facing docs live.

**Last updated:** 2026-11-30

**Last Python review:** 2026-11-09 — agent `master/` layout store, thread routes, chat/SSE, Postgres checkpoints.

## What this repo is

Travel Assistant is the product name. FOGG is the internal project codename. Use Travel Assistant in user-facing copy and project descriptions. Existing repository and tooling identifiers may retain FOGG.

| Area | Path | Status |
|------|------|--------|
| **Functionality modules** | `agent/src/gmaps/`, `agent/src/layout/`, `agent/src/web_search_tool/` | Google Maps, layout, and multi-provider web search functionality used by the agent |
| **Database backend** | `agent/src/backend/` | Shared async Postgres pool, SQL migrations, account-scoped persistence, and retrieval contracts |
| **Memory recall** | `agent/src/backend/memory/` | Account-scoped hybrid message recall; checkpointed presentation in `master/nodes.py` — see [`docs/memory-context.md`](docs/memory-context.md) |
| **Ideas** | `agent/src/backend/ideas/` | Account-owned capture inbox, quarantine checks, background enrichment, and replaceable queue adapter; new captures atomically append timeline notifications |
| **Frontend** | `frontend/svelte/` | SvelteKit browser app for phone and desktop web; chat/SSE, local layout sync, and OSM map — see [`frontend/svelte/README.md`](frontend/svelte/README.md) |
| **Shared presentation** | `frontend/shared/` | Common assets and presentation resources for the web UI and browser extensions; owned by `fogg-ui` |
| **Agent** | `agent/` | LangGraph ReAct harness — see [`agent/README.md`](agent/README.md) |
| **Provider gateway** | `gateway/` | Standalone Go service for forwarding provider calls and reserving quotas in dedicated Redis — see [`gateway/README.md`](gateway/README.md) |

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
| `agent/src/gmaps/requests/` | `gmaps.requests` | `GoogleMapRequest[T]` subclasses — `call()` through the provider gateway |
| `agent/src/gmaps/quota/` | `gmaps.quota` | Legacy reports (Redis/SQLite) and Google SKU definitions |
| `agent/src/backend/` | `backend` | Postgres migrations and async profile storage. Run `uv run python -m backend.migrate` to apply migrations explicitly. |
| `agent/src/backend/messages/` | `backend.messages` | Shared full-message archive and replay, reusable inside feature transactions; notifications and chat use the same history. |
| `agent/src/backend/etl.py`, `agent/src/backend/pipeline/` | `backend.etl`, `backend.pipeline` | Shared PGMQ worker template, delivery fencing, and working documents. |
| `agent/src/backend/places/` | `backend.places` | Account-owned Places, sourced notes schema, geographic types, and ordered geocoder resolution. |
| `agent/src/backend/memory/retrieval/` | `backend.memory.retrieval` | Account-scoped hybrid BM25 + pgvector indexes, configurable Ollama embeddings, and stable async `add_point`, `remove_point`, `search` API. |
| `agent/src/backend/ideas/` | `backend.ideas` | Capture schemas, quarantine checks, enrichment workflow, and the Postgres queue adapter. |
| `agent/src/backend/itineraries/` | `backend.itineraries` | Account-owned itinerary snapshots and the `list_saved_itineraries` and `save_itinerary` agent tools. |

**Call pattern:** construct a request (e.g. `PlacesTextSearchRequest(...)`), then `await req.call()`. The standalone gateway owns live quota reservations and reporting.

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

Run unit tests: `uv run pytest -m unit` (same as pre-commit). Integration: `uv run pytest -m integration`.

### Browser UAT

Browser acceptance scenarios and the isolated Playwright runner live in [`uat/`](uat/README.md). Use [`fogg-uat`](.agents/skills/fogg-uat/SKILL.md) to prepare the debug stack or run a named scenario with disposable services and reusable pre-sequence checkpoints. Before executing a UAT scenario, read [`uat/AGENT_RUNBOOK.md`](uat/AGENT_RUNBOOK.md) and the scenario under `uat/tests/`. Each isolated UAT run starts Arize Phoenix, enables agent tracing, and exports spans (including LLM inputs and outputs) into that run's artifacts. Use synthetic data only; never trace credentials or real personal data. Do not reset local data or call paid providers without explicit authorization. Fix UAT test infrastructure, setup, and artifact problems autonomously and rerun; discuss fixes only when they require production-code changes. Keep `uat/tests/` to folders and Markdown scenario files only; mirror its paths under `uat/results/` and write each run's artifacts and YAML report there.

### Prompt tuning

Use [`fogg-prompt-tuning`](.agents/skills/fogg-prompt-tuning/SKILL.md) to replay clipped UAT spans from [`prompt-tuning/`](prompt-tuning/README.md). Run every scenario in the prompt suite five times per candidate and record per-trial judgments in the local results ledger.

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

## Working and review standards

- Questions call for investigation and an answer. Plans call for recommendations. Edit when asked to implement, fix, add, refactor, or otherwise act. Do not turn a discussion comment into an unrequested edit.
- Keep replies concise by default; include enough detail for implementation, review, risks, and validation.
- Prefer readable, intention-revealing names and simple control flow. Follow the Boy Scout Rule, but avoid abstractions, classes, dependencies, or defensive branches without a present use. Avoid duplication when a single clear owner can handle the behavior.
- Functions should have one clear responsibility. Keep arguments at one level of abstraction. Do not create production parameters solely to make tests injectable; patch dependencies in tests instead.
- Keep the production path direct and obvious. Remove wrappers, forwarding helpers, optional hooks, and configuration parameters when no production caller needs them. Do not preserve speculative extension points without a concrete use.
- Keep the logic that assembles one result together. Avoid spreading construction of a model request, persistence record, or API response across layers unless each layer has a distinct responsibility.
- Treat inputs according to their role and lifetime. Instructions, request metadata, durable conversation history, transient context, and tool results are distinct data; represent and persist them accordingly rather than merging them into one generic message list by convenience.
- Make declared interfaces match actual use. Pass typed domain/state values through typed constructors instead of shape-compatible dictionaries where a named model exists. Keep annotations accurate for runtime and static type-checker contracts.
- Use type hints on public functions and meaningful internal boundaries. Public functions and classes need concise Google-style docstrings; update comments when behavior changes and remove stale comments.
- Use Pydantic for external and persisted data validation where appropriate. Prefer `X | None`, strict `zip()` where lengths must match, and the configured Ruff checks. Dependency management uses `uv`.
- Use `with_structured_output` with a Pydantic schema whenever an LLM must return structured data. Leave parsing and validation to the structured-output adapter. Do not extract JSON from model response text or fall back to parsing it by hand.
- Use async for I/O-bound code. Keep blocking work off the event loop. Retry only explicitly transient external failures, with bounded Tenacity policies; never retry programming or validation errors.
- Catch only errors a layer can handle. Translate expected domain errors at the API boundary; allow unexpected failures to surface. Clean up resources with `finally` or context managers and preserve original exceptions with bare `raise`.
- Tests use pytest under `agent/tests/`; keep unit tests isolated from network/provider APIs and live services. Use fakes or mocks for external calls, and mark infrastructure-dependent integration tests. Prefer focused tests of behavior over implementation details. Run relevant tests and required checks for code changes.
- Never place secrets in source, fixtures, logs, responses, or Git. Keep `.env` local and `.env-template` placeholder-only. Do not disable TLS verification in production, interpolate untrusted values into SQL or shell commands, store passwords in plain text, or use wildcard credentialed CORS in production. Avoid logging request bodies, secrets, or PII.
- Keep FastAPI routes async for I/O, typed with Pydantic request/response schemas, and thin. Use dependencies for transport authentication and shared resources; keep business logic in its owning module. Discuss endpoint additions with the user before implementing them.
- Commit messages use Conventional Commits with a short imperative lowercase subject (`feat`, `fix`, `chore`, `docs`, or `test`; optional scope). Split unrelated work. Commit or push only when asked; never skip hooks or force-push without explicit instruction.

Use [`fogg-commit`](.agents/skills/fogg-commit/SKILL.md) when asked to group changes, propose commit messages, or create commits.

### Python review

Use [`python-code-review`](.agents/skills/python-code-review/SKILL.md) for requested repository-wide Python reviews. Update this file when repository layout or entrypoints change; report findings in the review response. Python review guidance is consolidated in the skill and its FastAPI reference.

## Agents directory

[`agent/`](agent/README.md) — LangGraph ReAct harness (`master` package at `agent/src/master/`). From **repo root**: `uv sync`; optional `cp agent/.env-template agent/.env`; `uv run uvicorn api.app:app` (or `./scripts/run-agent-debug.sh`). API contract: [`docs/agent-api.md`](docs/agent-api.md). Package map (under `agent/src/master/`):

| Module | Role |
|--------|------|
| `api/routes/chat_handlers.py` | Chat streaming, turn context, and SSE framing |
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

The provider gateway runs in its own Compose project. The debug skill and UAT
runner start it separately with `./gateway/start.sh --no-recreate`. App Docker
profiles connect to the gateway when it is available. Use `--init` for
intentional first-time creation of its persistent quota volume.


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
- Name project-defined `typing.Protocol` classes with a `Protocol` suffix (for example, `RetrievalProtocol`); keep concrete implementation names unchanged.
- Name canonical Pydantic record models after their storage tables in singular PascalCase, such as `AgentChatMessage` for `agent_chat_messages`, `Idea` for `ideas`, and `Place` for `places`. Match persisted columns and nested payloads. Let repositories handle storage codecs and database-generated values. Keep input and presentation models separate when their fields differ from the stored record.
- Keep provider selection behind the agent-facing tool schema. Search provider adapters return normalized results and must not expose provider-specific inputs to the model.
- Keep SSE formatting and handling in `<package>/sse.py` when a functionality package needs it.
- Keep imports flowing from shared utilities or laterally between functionality modules; do not make functionality modules depend on agent packages.
- Package `__init__.py` files only re-export public names through `__all__`; keep implementation and other logic in regular modules.
- Configure Python, FastAPI, and Uvicorn logging centrally through `utils/logging_config.py`. Agent log output is one rotated JSONL stream at `.data/logs/agent.jsonl`; do not add module-specific log files or log request bodies/secrets.

### Model memory and token limits

- Keep the Travel Assistant harness at a **32,768-token Ollama context window** for development and UAT. Test near that limit so trimming and turn completion are exercised at the intended operating edge.
- The default `AGENT_MAX_INPUT_TOKENS=20000` is a separate, estimated message-trimming budget. The runtime window also needs room for tool schemas and generated tokens, including thinking tokens.
- The master graph defaults to seven LangGraph supersteps per turn. The model checks LangGraph's remaining step budget and answers without tools when another tool round would leave too little room to finish.
- A local smoke test on the **RTX 3090 (24 GiB)** loaded `lfm3:1.7b` fully on the GPU with a **262,144-token** window, one inference slot, and an FP16 KV cache. The cache took about **3.0 GiB**, total GPU usage increased by about **5.6 GiB**, and about **16.9 GiB** remained free. A short generation succeeded. Latency with a nearly full prompt was not measured.

### Message persistence

- Persist complete LangChain message payloads in `agent_chat_messages`; use `backend.messages` public write/replay functions. Preserve IDs, tool pairs, content blocks, and notification metadata. UI history and notifications share this ordered archive; LangGraph checkpoints additionally store execution state.

### Authorization at data boundaries

- Use `ContextVar` universally to propagate request-scoped credentials (`utils.authorization`). Set credentials at HTTP admission and reset context at request completion; intermediate logic and repository/helper signatures must not accept or forward headers, tokens, or credential objects. Storage boundaries read credentials from context. Never put credentials in model inputs, tool schemas, checkpoints, traces, or logs.
- Protected retrieval and persistence boundaries resolve and verify credentials immediately before reading or writing account-owned data. Derive the account scope from verified credentials; never trust an account ID from a tool call or business payload.
- Business data models such as `RetrievalPoint` are identity agnostic. SQL helpers such as `upsert_document` require credentials from context and insert the verified account scope internally. Apply the same ownership predicate to reads, updates, and deletes.
- Keep transport admission checks (including cookie Origin checks) at HTTP entry. Boundary checks complement those checks. Preserve web-cookie and extension-token verification rules.
- Background workers have no live user request: use an explicit trusted job authority, bound to the persisted account-owned job; do not invent bearer tokens or reuse expired request context. Authentication/session tables are bootstrap infrastructure and must remain accessible to the identity verifier without recursive authorization.
- Profile, Ideas inbox, itinerary summaries, layout, transcript, tool preferences, and provider credential repositories derive account scope from `utils.authorization`; their feature APIs take no account ID. Keep account IDs only in storage records, transport path compatibility checks, authentication bootstrap, explicit maintenance/jobs, and LangGraph checkpoint partitioning. Chat orchestration takes only the chat request; `checkpoint_thread_id()` verifies credentials from context to select its partition. Explicit target lookup is confined to guarded development maintenance. The account context used for logging is metadata, never authorization.
