<div align="center">
  <img src="assets/fogg-flip-panel.svg" alt="FOGG travel agent split-flap panel" width="640">
</div>

# FOGG

I discovered (quite late I suppose) that Google Maps provides monthly free calls under its
pay-as-you-go scheme. So all along I had the tools to build an agentic travel agent. Quite sure that
is not a novel idea. Agentic (insert idea here). Really? Hasnt someone else already done that? Sure
but its not mine you see. I want my own.

Specifically, I want something that is personalized, empathetic, pathologically meticulous and yet
quick witted. In my own travel experiences, I never have the time to plan in depth leading up to my
trip. I often then find myself cutting corners and convincing myself to accept something less than
ideal because that was all I could find in that time. So I never get to the best set of options my
budget can buy. Worse, when things go wrong, as they inevitably do, I have no backup plan and the
less than optimal travel plan becomes worse.

Sure its all an adventure and I still enjoy the process of meeting problems, solving them and
enjoying the moment. **But** I could do with less worrying and more carefree enjoyment. With total
faith in the plan, one can still enjoy the surprises of serendipitous discovery without constantly
thinking two steps ahead.

I guess thats where this agent comes in. Its your butler and travel agent. Im not that ambitious -
for starters its not going to be this amazing thing on your phone that helps you rebook your
itinerary everytime theres an issue. Its just a smart suggestion machine. And
your decisions to follow or not will give it clues about your preferences.

## Build log

### 2026-10-27 — In-process Google Maps client

- Added **`gmaps`**: each Google operation is a **`GoogleMapRequest`** subclass (Pydantic + `call()` / `check_quota()` → `QuotaBalance` with **used** and **balance**).
- **Cache**, **quota** (Redis, per-HTTP-attempt billing), and **retry** (tenacity in `requests.base`, tuned via **`GMAPS_REQUESTS_BASE_*`**) live on the base class; SKUs are declared on each request type.
- Eight public request classes (Places, Routes, legacy Geocoding/Directions). See **`docs/gmaps-client.md`** and **`AGENTS.md`** (repo map for agents).
- **Tests**: `agent/tests/test_requests.py` (all request classes + quota/retry/cache; fakeredis).
- **`benchmarks/`**: mocked HTTP via `PlacesTextSearchRequest`, overhead vs simulated latency, `python -m benchmarks` CLI.

### 2026-11-15 — Agent service, local stack, and browser app

- Reorganized the Google Maps client into the agent service and added a FastAPI application with chat, streaming, layout, transcript, and development reset routes.
- Added a local Docker development stack for Postgres, Redis, Ollama, and Phoenix, plus host reload scripts, Compose profiles, health checks, and Bruno requests.
- Replaced the Flutter scaffold with a Svelte browser app using Leaflet and OpenStreetMap tiles. The API remains a separate service.
- Expanded the travel domain and integration documentation, and refreshed repository orientation and development tooling.

### 2026-11-18 — ReAct agent and travel journeys

- Reorganized the master agent around LangGraph ReAct components, with clearer state, nodes, tools, and simulation boundaries.
- Documented travel planning and execution journeys, including itinerary exploration, pre-event reminders, and disruptions.

### 2026-11-21 — Tool control, search evaluation, and onboarding

- Modularized functionality tools and provider credentials. Added priority ordering for tool calls and an LLM evaluation loop for search results, with SSE progress and comments.
- Added reusable tool menus and credential entry to the dialogue UI.
- Removed viewport-action history from the agent's conversation context while retaining viewport synchronization.
- Added account creation, persistent authenticated sessions, profile and immigration-status storage, and login/registration screens.
- Rewrote the Postgres baseline for the first runnable account-aware schema and documented the API and onboarding contract.

### 2026-11-22 — Itineraries and ideas capture

- Added account-scoped trip and itinerary storage and API support for listing saved itineraries.
- Added floating itinerary photo tiles over the map, with representative and default imagery.
- Added the ideas capture pipeline: authenticated extension capture, quarantine checks, background enrichment, and a replaceable queue adapter.

### 2026-11-29 — Browser companion and retrieval foundation

- Added a reusable debug-stack skill and standardized agent package exports and data-boundary authorization. Account scope is resolved from request credentials at storage boundaries.
- Added authenticated extension chat, streaming, history, and screenshot capture API support.
- Built the Chrome on-page companion with a glass orb, dialogue, keyboard shortcut, streaming chat, history, and idea capture.
- Added the retrieval package with configurable text embeddings, pgvector, BM25, and a shared ranking interface. The underlying storage and embedding model can be replaced behind its public API.

### 2026-11-30 — Shared messages, presentation, and memory context

- Added full LangChain message archival and replay. Tool calls, tool results, content blocks, IDs, and notification metadata are preserved for history and checkpoints.
- Idea captures now append a durable timeline notification in the same database transaction as the idea. Web and extension clients receive it through the existing history API.
- Added authenticated preference-summary persistence.
- Established shared chat notification styles, idea cards, and split-flap mascot assets in `frontend/shared/` for the web app and extension.
- Added five-second history polling with stable-ID reconciliation, pause/resume behavior, and extension transcript synchronization. Improved capture context for images and linked images.
- Established the engine-independent memory recall contract. Relevant facts become transient notification-tagged model context for the current turn and stay out of checkpoints and history. The memory engine is not connected yet; the default adapter returns no memories.
- **Checks on this checkpoint:** 205 Python unit tests, 3 web tests, and 29 extension tests; Svelte and TypeScript checks and commit hooks passed.

### 2026-12-06 — Background indexing, place-aware recall, and geocoding

- Moved retrieval under `backend/memory/retrieval/` and added Postgres-backed place resolution with account-scoped PostGIS points, boundaries, and links to messages, ideas, trips, and itinerary versions.
- Added geocoding adapters for public Nominatim and quota-controlled Google Maps. Local Nominatim and Photon remain reserved adapters. Added an experiment report comparing geographic data and geocoding options.
- Added a shared `backend.etl.ETLProcess` worker template and PGMQ queues for Ideas ingestion and memory indexing. Source writes enqueue their first stage transactionally. Stages use bounded retries, dead letters, and operator replay.
- Added asynchronous message enrichment and indexing. Eligible user and assistant messages are place-extracted, resolved, and published to BM25, Ollama embeddings, and geographic links in the background.
- Expanded memory recall to return up to three neighboring conversation snippets, three relevant ideas, and related places in separate agent-readable sections. Trips and itineraries have reserved, unimplemented sections.
- Standardized LLM structured output through `with_structured_output` for Ideas enrichment, prompt-injection classification, and tool evaluation.
- Documented the indexing pipeline, geocoding experiment, and expanded memory context contract. Added focused recovery, indexing, recall, and provider tests.
- **Checks on this checkpoint:** 79 backend tests passed for the indexing and geocoding work; 24 recall and message-context tests passed against disposable Postgres with PGMQ. External model and geocoder calls were mocked.

### 2026-12-07 — Model-guided place resolution and live idea capture

- Changed Idea place resolution to ask the structured-output model to choose from bounded, country-aware geocoder candidates or return no match. Resolution now has a clear linked/not-found outcome rather than passing an ambiguous result downstream.
- Ran the `add-new-idea` browser UAT against public Nominatim and local Ollama, using isolated Postgres and Redis. All seven steps passed: the extension captured the temple photo and page context, saved the idea, linked it to the canonical Zenkōji Temple record with Nominatim coordinates, and showed the persisted notification again after reload.
- Confirmed the live UAT did not call Google Maps APIs. The report and sanitized database evidence are in [`uat/results/extension/add-new-idea/2026-12-07T15-00-55-877Z/`](uat/results/extension/add-new-idea/2026-12-07T15-00-55-877Z/).
