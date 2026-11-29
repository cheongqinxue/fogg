# LangGraph ReAct agent (this repo)

[LangGraph application layout](https://docs.langchain.com/oss/python/langgraph/application-structure): Python package **`master/`** at **`agent/src/master/`**, **`langgraph.json`** in **`agent/`**, Bruno under **`agent/bruno/`**.

The **`graph`** package is included in the **repository root** `uv` project (`pyproject.toml` hatch sources map `agent/src/master` → import name `master`). Use **one venv at repo root** — no separate `agent/pyproject.toml`.

Model backend: **OpenAI-compatible API** via **`ChatOpenAI`**. Defaults: **Ollama** + **LFM3 1.7B** (`lfm3:1.7b`). Same code path works for **vLLM** / **SGLang** — change **`OPENAI_BASE_URL`** and **`AGENT_MODEL`**.

## Turn context

Memory recall is called once per chat turn. Relevant facts are supplied only to
that turn's model inputs and SSE, never checkpoints or message history. The engine
is not wired yet; the initial adapter returns `None`. See
[`docs/memory-context.md`](../docs/memory-context.md) for the replaceable contract.

## Prerequisite: Ollama

```bash
ollama pull lfm3:1.7b
ollama serve   # default http://127.0.0.1:11434
```

Quantized variant: `lfm3:1.7b-q4_K_M` — set `AGENT_MODEL` accordingly.

## Setup

From **repository root**:

```bash
uv sync
cp .env-template .env
# set FRONTEND_WEB_PORT_* and AGENT_API_BASE_URL; copy agent section to agent/.env for LangGraph dev
```

**LangGraph CLI** (`cd agent && uv run langgraph dev`) reads **`agent/.env`** only — duplicate relevant vars there if needed.

## Run (FastAPI)

From **repository root** (uses root `.env` if your shell exports it, or prefix vars):

```bash
uv run uvicorn api.app:app --reload --host 127.0.0.1 --port "${AGENT_INTERNAL_PORT:-8080}"
# alternate entry: uv run uvicorn api.main:app
```

With Docker for Ollama/Redis/Postgres (no agent container): **`./scripts/compose-up.sh debug-agent`**, then:

```bash
./scripts/run-agent-debug.sh          # repo root
# or
./agent/scripts/run-api-reload.sh     # same thing
```

- `GET /v1/health` — liveness
- `POST /v1/ideas` — extension-only capture; persists the inbox item in quarantine before checking or enrichment
- `GET /v1/ideas` — authenticated account inbox (newest first, cursor pagination)
- `GET /v1/ideas/{idea_id}` — authenticated account-scoped idea status and enrichment
- `POST /v1/users/{user_id}/chat` — JSON `{"message":"...", "client_context": optional}` — one full turn
- `POST /v1/users/{user_id}/chat/stream` — same body, **SSE** (`text/event-stream`): `tool_call_start` (`name`, `arguments`, `run_id`), `tool_call_end` (`name`, `arguments`, `output`, `tool_call_id?`), `assistant_delta`, then `assistant_done`
- `GET /v1/users/{user_id}/messages` — full serialized message history with client display fields
- `DELETE /v1/users/{user_id}/messages` — clear transcript and LangGraph history; preserves layout
- Layout and map: `GET|POST /v1/users/{user_id}/layout…` — viewport changes are saved through debounced `layout/sync`

Full request/response reference: [`docs/agent-api.md`](../docs/agent-api.md).

**Bruno:** [Open Collection](https://docs.usebruno.com/get-started/bruno-basics/open-collection) → [`bruno/FOGG-Agent`](bruno/FOGG-Agent). Pick environment **`local`** (host agent on **8080**) or **`docker`** (**18080**). Requests under **v1/**.

**CORS:** `CORS_ORIGINS` (comma-separated) or `*` (default). Tighten in staging/production.

## Postgres schema

Compose creates the Postgres database. FOGG builds its tables inside the database
configured by `AGENT_DATABASE_URL` or `DATABASE_URL`.
[`src/backend/migrations/0001_baseline.sql`](src/backend/migrations/0001_baseline.sql)
defines the pre-release schema. Edit that baseline while building the first
runnable release. After release, freeze the baseline and add numbered migrations
for schema changes. The migration runner checks the checksum recorded in each
database.

Dev and test API startup apply pending migrations. For production, run this once
with a database role that can make schema changes before starting the API:

```bash
uv run python -m backend.migrate
```

Production startup requires FOGG migrations to be current. The LangGraph
checkpointer still initializes its own separately managed tables. The FOGG
pool is shared by profile, transcript, layout, and tool configuration queries.

The message archive stores complete LangChain `{type, data}` payloads in JSONB.
`backend.messages.append_message(message)` and `append_messages(messages)` derive
ownership from request credentials and upsert stable message IDs. Agent/tool
node completion callbacks persist outputs for both normal and streamed turns.
`await backend.messages.load_message_chain()` returns an ordered `BaseMessage` list
suitable for graph input. System context, tool requests/results, notification
metadata, and content blocks are retained; LangGraph checkpoints independently
preserve execution state. History API responses include the canonical payload
plus derived display fields. Notifications render within the same timeline.


The FastAPI lifespan also starts one async Ideas worker. Captures are saved to
the `ideas` inbox before the worker checks them; Postgres scheduling state lives
in the queue adapter's `idea_queue_jobs` table. The worker uses browser-captured
page context and downloads only image bytes for the image availability check.
A new Idea and its capture notification commit together. Notifications are saved
through `backend.messages`, shared by feature modules and API handlers; backend
code does not depend on the HTTP package. Capture retries do not duplicate the
notification, and queue failures can be retried without losing the saved event.

Caption generation and suspicious-content review use the configured agent model.

Trips belong to accounts and may have several itinerary versions. Each version
stores ordered home, activity, and route steps. A trip can select one version
from its own versions. The planning workflow will validate complete paths before
saving them.

### Account authorization

User-facing repositories for profiles, ideas, itinerary summaries, layouts,
transcripts, tool preferences, and provider credentials take business inputs
without account IDs or credential arguments. HTTP admission binds credentials
to a `ContextVar`; intermediate functions do not forward them. Repositories and
SQL helpers read and verify private request credentials through
`utils.authorization` immediately before data access and derive their SQL scope
from the verified account. The HTTP layer retains bearer/session admission,
cookie Origin checks, and account-path mismatch checks. Credential context is
isolated per request and never included in graph state or checkpoints.

Session/account creation and identity lookup are authentication infrastructure.
The Ideas queue executes under its persisted job ownership, transcript backfill
runs during startup, and development resets use explicit maintenance authority;
these flows do not pretend to be live user requests. LangGraph partition keys
remain an explicit account boundary.

`from backend import save_preference_summary` exposes an async write helper:
`await save_preference_summary(summary)` inserts or replaces the authenticated
account's preference summary, preserves its trip summary, and refreshes
`updated_at`. It returns whether the account exists and rejects blank text.

### Retrieval indexes

`src/backend/retrieval/` provides an account-scoped hybrid index behind
`create_retrieval()`. `add_point(point)`, `remove_point(point_id)`, and
`search(query)` derive account scope from private request credentials, verified
at the persistence boundary. `RetrievalPoint` contains no account ID. These operations use both a
Postgres inverted index scored with BM25 and a pgvector cosine index. Results
are merged with reciprocal rank fusion. `retrieval_documents` contains derived
search text and metadata only; source records remain authoritative in their
feature tables. Postings, vectors, and documents cascade when their account or
document is removed. Similarity search is exact for now, with SQL filtering by
account, model, and dimensions before candidates are ranked.

Embedding generation is lazy and async-facing; Sentence Transformers work is
sent to a worker thread. The default is `google/embeddinggemma-2` at 256
dimensions on CPU. Both the model and `RETRIEVAL_EMBEDDING_NUM_DIMENSIONS` are
configurable; dimensions can be changed from 1 to 4096 subject to the selected
model's output support. Embedding runs on CPU to keep the GPU available for the
chat model. Prompt names are configurable too; blank uses EmbeddingGemma's
query/document prompts and sends no prompt for other models, while `NONE`
explicitly disables the named prompt. The adapter accepts Sentence Transformers multimodal payloads;
resolving account-owned media keys into safe local image/video inputs belongs to
the calling feature, not the model adapter. No URLs are fetched during embedding.

Install embedding dependencies with `uv sync --extra retrieval` (the agent
container includes this extra). Change model/dimension settings, then
re-embed source records before relying on vector search for the new
configuration; old vector versions are retained so switching back does not
require another rebuild. The default model is downloaded from Hugging Face on
first use if not already cached.

The Postgres image is built from `docker/postgres/Dockerfile`, which preserves
PostGIS and compiles pgvector. The baseline now enables the `vector` extension.
Because this project is still pre-release, schema changes go directly into the
baseline. An already-initialized development database has the previous baseline
checksum; do not restart it against the edited baseline without resetting that
development database or explicitly handling its migration history.

With `FOGG_ENV=dev` and `IDENTITY_BACKEND=password`, API startup creates the
debug login `user@fogg.com` with password `password` if that email is unused.

To exercise baseline bootstrap against local Postgres, set
`FOGG_TEST_POSTGRES_URL` and run `uv run pytest agent/tests/test_database.py`.
The tests create and remove isolated schemas.

## Run (LangGraph CLI — optional, Studio)

```bash
cd agent
uv run langgraph dev
```

`langgraph.json` loads `agent/.env` if present. API defaults to `http://127.0.0.1:2024` when the CLI starts.

Studio and direct graph calls have no authenticated account context by default.
They can run account-independent tools such as `echo_destination`. Use the
FastAPI chat endpoints to run tools with a signed-in account's credentials and layout.

## Invoke in Python

```python
from master.agent import graph  # lazy singleton

result = graph.invoke(
    {"messages": [("user", "Say hello and use echo_destination for Paris.")]}
)
```

## Streaming

Use `graph.astream()` or `graph.astream_events()` on the compiled graph (see LangGraph docs).

## Environment

| Variable | Purpose |
|----------|---------|
| `OPENAI_BASE_URL` | OpenAI-compatible root, default **`http://127.0.0.1:11434/v1`** (Ollama); vLLM/SGLang use their `/v1` base |
| `OPENAI_API_KEY` | Sent as `Authorization`; Ollama ignores it — default `ollama` |
| `AGENT_MODEL` | Server model id (default `lfm3:1.7b`) |
| `RETRIEVAL_EMBEDDING_MODEL` | Sentence Transformers model id (default `google/embeddinggemma-2`) |
| `RETRIEVAL_EMBEDDING_NUM_DIMENSIONS` | Truncated vector dimensions (default `256`) |
| `RETRIEVAL_EMBEDDING_QUERY_PROMPT` / `RETRIEVAL_EMBEDDING_DOCUMENT_PROMPT` | Prompt overrides; blank uses model defaults, `NONE` disables |
| `AGENT_DATABASE_URL` / `DATABASE_URL` | Postgres for LangGraph thread checkpoints (required) |
| `CORS_ORIGINS` | FastAPI CORS: `*` or comma-separated origins |
| `AGENT_INTERNAL_PORT` | Uvicorn listen port when run locally (match `AGENT_API_BASE_URL`) |

## Web search providers

The master agent exposes one `web_search` tool and one `web_extract` tool. Provider
selection is internal: configured providers are tried in `WEB_SEARCH_PROVIDER_ORDER`
and search stops at the first provider that returns results. Missing keys are skipped.
Supported adapters are Tavily, Exa, and Firecrawl. Set the corresponding
`TAVILY_API_KEY`, `EXA_API_KEY`, and `FIRECRAWL_API_KEY` values when ready. Each
search result is normalized to title, URL, and snippet while retaining its source
provider. Search and extraction results use the shared async Redis cache when
`WEB_SEARCH_CACHE_ENABLED=true` (default), with a one-hour TTL by default. Redis
outages are treated as cache misses, and cache-write failures do not fail or delay a
successful provider response. Extraction uses the same provider order and caps
returned content at 20,000 characters.

Brave is not enabled as an adapter yet: its API documentation currently prohibits
retaining API data, while this app persists tool messages in checkpoints and captures
tool I/O for debugging. We need to resolve that retention conflict before routing
requests through Brave.

## Layout

```
agent/
├── bruno/FOGG-Agent/
├── langgraph.json
└── src/
    ├── master/       # LangGraph harness, graph state/tools, checkpoint integration
    ├── api/         # FastAPI app, routes, transcript endpoints, dev reset
    ├── layout/      # independent layout functionality (store, sync, map tool)
    ├── gmaps/       # Google Maps client functionality; import name remains gmaps
    ├── web_search_tool/ # provider adapters and web_search/web_extract tools
    ├── ideas/         # inbox capture, quarantine checks, enrichment, and isolated queue adapter
    └── utils/ # shared DB, environment, and request-context helpers
```

Agent, layout, and Maps client tests live in **`agent/tests/`** (imports include `master.*`, `api.*`, `layout.*`, and `gmaps.*`).

# Simulated agent scenario

With `FOGG_ENV=dev`, the agent replaces Google Maps and web provider tools
(`web_search`, `web_extract`) with simulations. The local LFM judge still runs
normally; only external provider calls are intercepted.
All entries in `master/simulations/__init__.py` are available simultaneously.
Each case maps expected argument values to a response. Expectations support
regular expressions, nested dictionaries, inclusive numeric ranges, and a
geographic center with a maximum distance. Unmatched calls return a tool error;
they never reach Google. Original tool schemas and validation are preserved.
The Nagano resort fixtures are fictional. The S&P 500 and Busan web-search
fixtures are also simulated, and their outputs are labeled as test data. An
unmatched search or extraction raises `SimulationError` rather than falling
through to a live provider. Local tools such as map viewport remain active.
Restart the agent after changing the environment or scenarios.
Simulated external tool calls wait asynchronously for one second, including
unmatched calls. Tests or custom graphs can override this with the
`delay_seconds` argument to `simulated_tools`.
The Nagano scenario includes fictional driving responses from Shinshu
Matsumoto Airport to the three fictional ski locations. Their encoded
polylines are straight lines, and their durations and distances are sample data,
not navigable routes or travel estimates.

Text and nearby search use fixed Pro-tier field masks defined in
`gmaps/requests/search_fields.py`; the agent does not choose the mask. Fields
include place identity, names, coordinates and other Pro data where available.
Ratings and reviews require higher tiers and are not in these search responses.
Place Details also uses a fixed Pro-tier mask. Route and route-matrix tools use
fixed masks for route, leg, and step details, geometry, and matrix status; route
optimization additionally requests the optimized waypoint order. Route request
features such as traffic awareness and waypoint optimization can select a
higher billing tier even with these fixed masks.

Every agent-facing tool schema requires a positive integer `priority`; `1` is
highest priority. When the model requests multiple tools in one response, each
call must use a unique value. The master tool node rejects missing or duplicate
priorities with feedback for the model, then executes valid calls in ascending
priority order. For physical-place discovery, the system prompt prioritizes
Google Places tools over web research.

`places_text_search`, `places_search_nearby`, and `web_search` form the limited
concurrency group. `AGENT_LIMITED_TOOL_MAX_CONCURRENCY` controls its wave size
(default `1`). If a batch exceeds that limit, the local LFM generates evaluation
criteria alongside the first tool wave, then judges the completed results. A
grade A stops queued calls; otherwise the judge chooses whether to continue or
ask the master to replan. Judge failures preserve results and allow queued calls
to proceed. `AGENT_TOOL_JUDGE_MAX_ATTEMPTS` controls attempts per judge operation
(default `3`).

The model input budget defaults to an estimated 20,000 tokens, leaving room in
the default 32,768-token Ollama context for tool schemas and generation. Set
`AGENT_MAX_INPUT_TOKENS` to suit the actual model context. Older graph messages
are trimmed from model input while checkpoints remain intact. The token count
is approximate and does not guarantee a model-specific context limit.

## Local Phoenix traces

The `debug-agent` and `full` Compose profiles start Phoenix with persistent
storage. Open `http://127.0.0.1:16006` (or `COMPOSE_PORT_PHOENIX`) to inspect
the `fogg-dev` project's agent, model, and tool spans. The host debug script
and container agent enable tracing by default. Set `FOGG_TRACING_ENABLED=false`
to disable it; set `FOGG_TRACING_PROJECT` to change the project. Host agents
use `FOGG_TRACING_ENDPOINT`; containers use `COMPOSE_AGENT_TRACING_ENDPOINT`
to set their respective OTLP HTTP endpoint, including `/v1/traces`.

Phoenix stores traces in the `phoenix_data` Docker volume. Traces include
conversation text and tool inputs and outputs. A failed trace export does not
prevent an agent request from running; spans are buffered and exported in the
background. They may be lost if Phoenix is unavailable or the process exits
abruptly.
