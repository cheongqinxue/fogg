# PGMQ pipelines and memory indexing

**Status** — Draft for review

FOGG will use PGMQ in its existing Postgres database for Ideas ingestion and memory indexing. The two pipelines share a versioned working document schema and queue adapter. Each pipeline has its own queue, so its workers and concurrency can be tuned independently.

A PGMQ message takes the place of the proposed indexing ticket. The working document stores intermediate results and progress. Workers can rebuild missing intermediate results from durable source records.

## Terminology and names

| Term | Name | Meaning |
|---|---|---|
| Source record | `SourceRef` when referenced | The authoritative message, idea, media item, or place. Its identity includes a source revision. |
| Working document | `WorkingDocument` | The durable state for processing one source revision through one pipeline. |
| Queue message | `StageMessage` | A small PGMQ payload containing `document_id`, `stage`, and `run_number`. |
| Stage | `StageResult` for its saved outcome | A retryable unit of work with declared prerequisites and a typed output. |
| Retrieval point | `RetrievalPoint` | The unit the search index returns. One source record can produce several retrieval points. |
| Dead letter | `DeadLetter` | A terminal stage failure saved for inspection and deliberate replay. |

- Use `ideas_ingestion` and `memory_indexing` as both pipeline names and PGMQ queue names.
- Use singular PascalCase for Python types and lower snake case for fields, tables, and stage names. Name stages with verbs such as `chunk_text`.
- Reserve `message_id` for chat messages. Use `queue_message_id` for PGMQ's transport identifier in application code and logs.
- Use the same field and stage names in stored records, logs, tests, and operator commands.

## Shared working document

Store documents in `pipeline_documents`. Every stage reads and updates this same schema. The stage outputs vary by stage and have typed schemas of their own.

| Field | Purpose |
|---|---|
| `schema_version` | Version of the working document format. |
| `document_id` | Stable identifier for this pipeline and source revision. |
| `pipeline` | `ideas_ingestion` or `memory_indexing`. |
| `source` | Source `kind`, `id`, and `revision`. |
| `run_number` | Increments on operator replay. Old deliveries cannot alter the new run. |
| `status` | `pending`, `running`, `completed`, `failed`, `rejected`, or `superseded`. |
| `stage_results` | Stage name to stage status, active attempt identity, typed output or output reference, and safe failure details when applicable. |
| `created_at`, `updated_at` | Lifecycle timestamps. |

The storage row carries the verified `account_id`. Workers resolve authority from the persisted job and source record. The queue payload carries references. Keep captured HTML and binary media in source storage and keep vectors or geometry in typed staging rows. Small stage outputs can live in the working document. Start with Postgres for durable intermediate state. Redis can cache reproducible outputs later if repeated work warrants it.

Enforce uniqueness across pipeline, account, source kind, source ID, and source revision. Repeated source events reuse the existing working document and do not enqueue duplicate initial work. A source revision identifies the content being indexed, independently of schema version and replay run number.

### Source revision defaults

Start at integer revision `1`. For the first release, index a completed chat message or a ready idea as a snapshot. Repeated saves of the same searchable content and retries reuse that revision. An idea's initial checks and enrichment are part of preparing revision `1`.

The revision matters when the same source ID can acquire different searchable content while older work is in flight. Compare the normalized searchable input on a message upsert. If it changes, increment the revision and schedule replacement indexing in the same transaction. Apply the same rule when editing or re-enriching an already published idea becomes supported. Transport metadata and status changes alone leave the revision alone. Avoid a general version history for the first release. Source deletion invalidates pending work and removes its published points.

## Ideas ingestion

```text
save capture + create memory working document + enqueue check_capture
    |
    v
check_capture -> enrich_idea -> publish_idea
                                    |
                                    v
                              memory_indexing
```

1. `check_capture` runs the existing quarantine checks. A policy rejection leaves a visible reason in the inbox and ends the pipeline as `rejected`.
2. `enrich_idea` produces the existing caption and location hint.
3. `publish_idea` marks the idea `ready` and enqueues `prepare_source` for its existing memory working document in the same transaction.

Preserve the current inbox states and capture notifications. Exhausted operational failures go to the dead-letter pool and leave the Ideas inbox in its corresponding failure state.

The initial capture insert starts indexing by creating a pending memory working document in the same transaction. It also enqueues `check_capture` for Ideas ingestion. The memory document stays pending until the idea is ready, so a quarantined idea does not consume indexing retries or enter retrieval. A rejected idea closes the pending memory document as `rejected`. An exhausted ingestion job leaves it parked until successful replay or source deletion.

## Memory indexing

### Chat message eligibility

Memory owns the decision to index a message. Use `agent_chat_messages` as the
source and evaluate eligibility in the shared transcript write path. This starts
when each complete message is written, including the user message at turn start
and the assistant reply after its node completes. Save the message, create the
working document, and enqueue `prepare_source` in the same transaction.

- Index user-authored `HumanMessage` text and completed user-facing `AIMessage` text.
- Skip any assistant message that requests a tool or function call, including messages that also contain text. Skip tool and function results, system messages, and streaming chunks.
- Skip synthetic notifications, including human-role messages tagged with `lc_source`. Index a captured idea through the Ideas handoff when it becomes `ready`.

Transcript storage keeps the full message chain for history and replay. The
eligibility filter applies to the memory index.

```text
prepare_source
    |
    +-- chunk_text -> index_text --------------------------------+
    |                                                            |
    +-- extract_places -> resolve_places -> deduplicate_places --+--> publish_index
    |                                                            |
    +-- index_media ---------------------------------------------+
```

`prepare_source` checks the source revision, identifies applicable branches, and marks the others `skipped`. A standalone place can go straight to `resolve_places`. Parallel branches share the working document. The final stage runs once all required branches have succeeded or have a recorded skip.

| Stage | Responsibility |
|---|---|
| `prepare_source` | Load the authoritative source revision and schedule applicable branches. |
| `chunk_text` | Produce stable chunks for message or idea text and any available media transcript. |
| `index_text` | Stage embeddings and BM25 entries for message and idea chunks. Stage BM25 entries for transcript chunks. |
| `extract_places` | Use the LLM to extract and normalize place names from text. Keep each mention, its canonical lookup name, evidence, and description. Embed the description as a linked text point. |
| `resolve_places` | Use the canonical lookup name and its qualifiers to find a point or polygon through the Places resolver. Reuse geometry already supplied by a trusted source. Preserve unresolved or ambiguous outcomes so text and media can still publish. |
| `deduplicate_places` | Compare the resolved place with existing place candidates. Reuse a confirmed place identity or stage a new one, then link the source to the chosen identity. |
| `index_media` | Generate and stage the photo embedding. Skip other media types in the first release. |
| `publish_index` | Publish the complete new index revision and retire the previous one in a single transaction. |

### Retrieval point routing

| Subtype | Embeddings | BM25 | Geo |
|---|---|---|---|
| `MessageRetrievalPoint` | Text chunks | Text chunks | |
| `IdeaRetrievalPoint` | Text chunks | Text chunks | |
| `MediaRetrievalPoint` | Photos first. Audio and video are deferred. | Transcript chunks when audio and video are supported | |
| `PlaceRetrievalPoint` | Place description | Place description | Point or polygon on the saved place |

Index the saved place description for place lookup. Message recall returns message points by following place links. If the place already has trusted coordinates, skip geometry lookup and continue to identity resolution. When lookup fails to resolve a place, the description can still be indexed as text.

Give each subtype explicit routing. Derive point IDs from the source, subtype, and stable chunk or place key. Store the source revision separately so retries upsert the same staged outputs and publication can remove chunks absent from the new revision. Retrieval sees published revisions only. A failed reindex leaves the previous revision available while its source remains eligible and account access still holds. Source deletion must remove or hide published entries and fence off in-flight writes.

### Geographic lookup and place identity

1. **Extract names and context.** The LLM returns structured place mentions with the original name, a normalized lookup name, and qualifiers supported by the source, such as country, parent region, category, address, and unit or floor. Keep the source evidence. The normalized name is a search key and may still match several records.
2. **Resolve geometry.** Look up saved Places within the account first. On a miss, try configured geocoders in order. A clean miss or a transient provider failure advances to the next provider. An ambiguous result stays unresolved. If no provider returns candidates and one could not complete the lookup, surface unavailability to the stage retry policy. Retain the selected provider's identifier and geometry provenance when storage is permitted.
3. **Resolve duplicates.** Find existing account-scoped place candidates using catalog identifiers, names and aliases, addresses, and spatial proximity. Use the LLM to compare the evidence and return `same_place` with a supplied candidate ID, `distinct_place`, or `uncertain`. Equal coordinates only nominate candidates. Different units, floors, or establishments in one building may share a pin. A source identifier can confirm a match only at the same entity granularity. A building identifier alone cannot identify a unit.
4. **Publish links and geometry.** A confirmed match reuses the existing place ID and adds the source link. A distinct place gets its own ID and geo point, even when its geometry overlaps another place. An uncertain comparison remains unresolved and can be revisited. Validate the LLM's candidate ID and recheck candidates before publication if the catalog or account's place records changed. Preserve source links and geometry provenance so decisions can be reviewed.

Treat lookup misses and ambiguity as normal outcomes. Retry transient LLM or database errors under the stage policy. Test that alternate names for one place converge, while two units with the same coordinates stay distinct.

PostGIS stores account-owned points and boundaries on Places and links messages to them. Geo search follows those links and returns ranked message hits with the same point IDs as text retrieval. The message indexing worker extracts place mentions and calls the Places resolver. Recall uses saved places to build geographic queries. Public Nominatim is disabled by default for both recall and Ideas; memory recall can opt in only for a live user query, while Ideas retains its existing explicit setting. Message indexing may use a configured self-hosted Nominatim instance. See [GeoLM place recognition](geolm.md) for model and geocoder settings.

**Public Nominatim** is for occasional searches directly initiated by users. Configure an application identifier in `NOMINATIM_PUBLIC_USER_AGENT`, then pass `allow_public_nominatim=True` only for an eligible lookup of a public place name. Display OpenStreetMap attribution when using the results, and honour the ODbL. Use `NOMINATIM_PUBLIC_BASE_URL` to switch away from the public server if requested by OSMF. Redis caches results and limits the whole application to at most one request per second. Keep autocomplete, systematic collection, periodic indexing, and confidential queries out of this path. [Public Nominatim usage policy](https://operations.osmfoundation.org/policies/nominatim/)

**Google Maps Geocoding** is an optional account preference in `/tools`, off by default. The adapter goes through `gmaps` and uses the existing `google_maps` credential. It reserves one unit of the Geocoding SKU per attempt. The local count covers requests made through FOGG. Use Google results subject to the Geocoding API's storage and attribution rules when connecting the ingestion pipeline. [Google Geocoding API policies](https://developers.google.com/maps/documentation/geocoding/policies)

### Fast geographic recall and background recording

#### Step 1. Persist and look up place aliases

The unreleased baseline defines an account-scoped `place_aliases` table with `account_id`, `place_id`, the original `alias`, and a normalized `alias_key`. Writes and lookups use the same Unicode normalization, case folding, and whitespace handling. A composite foreign key cascades on place deletion. The lookup index starts with `(account_id, alias_key)`, and each normalized alias is unique per place. Different places in the account may share an alias.

Save aliases in the same transaction as a confirmed place record or link. Existing places can start with canonical-name matching and gain aliases the next time they are saved with confirmed alias data. The message and idea link tables keep their current schema.

#### Step 2. Enable the fast recall path independently

Enable GeoLM for foreground recall independently of background recording. The background message and idea pipelines continue to use structured LLM extraction and the recording-side place resolution policy. Foreground recall uses its result as a search target and leaves durable place identity and links to the recording path.

1. Use GeoLM to extract names from the current user message. Recognize exact country names locally, so a mention of Japan can search saved `JP` links on the first turn without calling a geocoder.
2. Check the account's saved place names and aliases by normalized exact match. Reuse a unique place match. If a name or alias matches multiple places, give those candidates to the GeoLM linker.
3. On a local miss, query the configured Nominatim provider for candidates. Send the place name as the geocoding query. Give the local linker the resulting candidate names and aliases, the current user message, and up to two preceding ordinary user or assistant messages. Keep the mention visible within the linker's token budget and omit the oldest supporting context first. Leave the mention unresolved if the linker cannot choose confidently.

Verify first-turn country recall with GeoLM enabled, exact matching across alternate spellings, ambiguous aliases, and linker context that fits within the model token budget. Verify that enabling foreground GeoLM still leaves background extraction on the LLM.

## Embedding inference

Use Ollama for text embeddings in the first release. Add an Ollama adapter behind `EmbeddingModelProtocol` and send bounded batches of message and idea chunks, including linked place descriptions, to `POST /api/embed`. Use the same embedding configuration for indexing and recall. Record the provider, model revision, dimensions, and preprocessing configuration as the vector-space identity. Build and publish a new index version when that identity changes.

Start with one background embedding request in flight across indexing workers. Keep pending work in PGMQ and treat Ollama HTTP 503 responses as transient stage failures under the existing retry policy. Ollama handles inference and short-term request buffering. PGMQ handles durable delivery, and the worker commits the vectors before acknowledging the stage. Measure chat and interactive recall latency during indexing before increasing concurrency. If the workloads compete, a separate Ollama instance can isolate request queues, with separate compute resources needed to isolate inference.

The Ollama embedding endpoint accepts text. Photos are the only media type in the first media indexing release and require an image-capable adapter. Audio, video, and transcript indexing are deferred. See the [Ollama embedding API](https://docs.ollama.com/api/embed) and [queue settings](https://docs.ollama.com/faq#how-do-i-manage-the-maximum-number-of-requests-the-ollama-server-can-queue).

## Transactions and worker lifecycle

1. **Register work with the source write.** Save the source, create the working document, and call `pgmq.send` for any stage ready to run on the same connection and in the same Postgres transaction. For ideas, the ready stage on capture is `check_capture`. A failure rolls back the source and its pipeline changes together.
2. **Claim and process.** Read a message with a visibility timeout. Commit the claim before running slow work such as inference, media processing, or geographic lookup.
3. **Guard the commit.** Lock the working document and check the source revision, run number, and current stage attempt. A worker whose claim expired must be unable to overwrite results or acknowledge a message reclaimed by another worker. Validate this against the pinned PGMQ version. An acknowledgement by queue message ID alone cannot establish ownership.
4. **Advance atomically.** Save stage outputs, enqueue newly eligible stages, and acknowledge the current message in one transaction. Serialize the decision to enqueue `publish_index` so multiple branches finishing together schedule it once.
5. **Recover missing outputs.** Rebuild the earliest missing prerequisite from the source and resume. Close obsolete work if the source was deleted or superseded. Dead-letter work whose required source or intermediate state should be recoverable but cannot be rebuilt.

See the [PGMQ SQL function reference](https://pgmq.github.io/pgmq/api/sql/functions/) for send, claim, visibility changes, and acknowledgement.

### Concurrent updates to the working document

Text, place, and media workers do expensive processing in parallel. Postgres serializes their short commits to the shared working document, including across processes and containers.

1. After processing, open a transaction and reload the working document with `SELECT ... FOR UPDATE`.
2. While holding the row lock, verify the source revision, run number, and current stage attempt. Update only the worker's own stage result on the freshly locked document. Never write back the document snapshot read before processing.
3. Under the same lock, check the prerequisites for `publish_index`. If every required branch has succeeded or been skipped and publication is unscheduled, mark it scheduled and enqueue it. Commit the stage result, any enqueue, and acknowledgement of the current queue message together.

If text and media finish at the same time, one worker commits first. The second worker acquires the lock, sees the first result, and adds its own. If those were the final two outstanding branches, only the second worker schedules publication. If either transaction rolls back, its stage result and queue changes roll back together.

## Retry policy

Every runnable stage has a named policy specifying `max_attempts`, `timeout_seconds`, `visibility_timeout_seconds`, and backoff. Start with **three total attempts** per stage delivery sequence. Use tentative retry delays of **5 seconds and 30 seconds**, with jitter. Give database-only stages short deadlines and media or model stages longer ones. Set visibility above the stage deadline and use guarded visibility extensions if a stage needs them. Count crash redeliveries against the stage's budget so repeated worker loss can reach the dead-letter pool.

Proposed starting limits:

| Stage class | Stage deadline | PGMQ visibility timeout |
|---|---:|---:|
| Local preparation, chunking, and publication | 10 s | 30 s |
| Capture checks, enrichment, text embeddings, place extraction, and place deduplication | 60 s | 90 s |
| Local geographic lookup | 10 s | 30 s |
| Original media embeddings, when enabled | 180 s | 240 s |

Start with one active stage per queue across the deployment and one background embedding batch in flight. The branch dependencies allow more workers later. Keep unreplayed dead letters until an operator resolves them. Retain replayed or dismissed entries for 30 days, subject to account and source deletion.

- **Transient failure** such as a timeout or a connection interruption retries the stage.
- **Permanent processing failure** such as an invalid working document or unsupported input goes straight to the dead-letter pool.
- **Expected outcome** such as no place mentioned, ambiguous geography, or quarantine rejection is recorded as a skip or rejection as appropriate.
- **Superseded work** closes once the worker confirms the source revision or run is obsolete.

## Dead-letter pool

Use one Postgres table, `pipeline_dead_letters`, for both pipelines. Record the terminal failure, update the working document and any affected source status, and acknowledge the PGMQ message in one transaction.

```text
dead_letter_id, document_id, pipeline, stage, run_number,
queue_message_id, attempt_count, source_revision,
error_code, safe_error_summary, failed_at, replayed_at
```

Provide operator commands `dead-letter list`, `dead-letter show`, and `dead-letter replay`. List should support filtering by pipeline, stage, and replay status. Replay checks that the source and revision remain eligible, increments the run number, and enqueues the failed stage or its earliest missing prerequisite with a fresh retry budget. Preserve the original dead letter and record its replay. Concurrent attempts to replay the same letter should schedule one run. Carry IDs and safe error summaries in logs and operator output.

## Delivery and verification

1. **Queue foundation.** Pin PGMQ in the existing Postgres image and add logged queues and pipeline tables to the development baseline. Put the shared adapter and models under `backend/pipeline/`. Keep Ideas stages in `ideas/` and memory indexing stages in `backend/memory/indexing/`.
2. **Port Ideas.** Move capture enqueueing into the source transaction and preserve inbox behavior. Reconcile unfinished legacy work at cutover so each job has one active consumer path.
3. **Add indexing in order.** Start with message and idea text using Ollama and BM25, then add geo resolution, followed by photo embeddings. Use the retrieval contracts at the boundaries that call the indexes.
4. **Verify recovery before enabling each source.** Cover rollback on enqueue failure, expired claims and stale workers, duplicate source events, concurrent branch completion, missing intermediate output, source edits and deletion, and concurrent dead-letter replay. Track queue depth, oldest ready message age, retries, and dead letters by pipeline and stage.

## Decision record

| Topic | Status | Decision |
|---|---|---|
| Queue and intermediate state | Decided | Use PGMQ for stage delivery and Postgres for working documents, stage results, and dead letters. |
| Source triggers and chat eligibility | Decided | Start on source save. Index user-authored messages and completed user-facing assistant replies. Start Ideas indexing at save and release its first stage when the idea is ready. |
| Text embedding service | Decided | Use Ollama for both indexing and recall. |
| First media type | Decided | Index photos. Defer audio, video, and transcripts. |
| Geographic providers and ambiguity | Partially decided | Use ordered geocoder failover and leave ambiguous geography unresolved. Use Nominatim for foreground candidate lookup. The remaining provider list is open. |
| Place extraction paths | Decided | Use GeoLM for fast recall and structured LLM extraction for background message and idea recording. |
| Place identity | Decided | Use LLM comparison for candidate duplicates. Shared geometry alone cannot establish identity. |
| Revisions and operating limits | Proposed defaults | Start at revision `1` and use the concurrency, retry, and retention defaults above. |

## Open decisions for review

- Which image embedding adapter should serve the photo index?
- Which area and feature categories should the first Overture import cover?

## Running the current implementation

The Postgres image includes PGMQ 1.5.1. Rebuild it when bringing up a database with the
updated baseline. The migration ledger checks the baseline checksum, so a database
created against an older pre-release baseline will require a fresh database or a
deliberate migration of its data.

The API saves eligible chat messages and their initial queue deliveries in one
transaction. Ideas captures do the same for the inbox row, notification, and first
quarantine stage. Workers share `backend.etl.ETLProcess` and run independently of
chat streaming. All queues use `pipeline_documents` for working state. Three
delivery attempts are allowed for transient failures. A failed stage appears in
`pipeline_dead_letters` with its document ID, run number, stage, and error type.
An operator can replay the current failed run with
`uv run python -m backend.pipeline.replay <document_id> <failed_run>`.

Message indexing runs `extract_places`, `resolve_places`, and `publish_index`.
It publishes one searchable point per message and replaces its place links, BM25
terms, and embedding atomically. An unambiguous account-owned name and country
match takes precedence over geocoders. Unresolved or ambiguous mentions are
omitted. Background lookups skip public Nominatim. Google geocoding retains its
account opt-in and quota controls; its geometry stays out of durable memory.
Deleting a transcript message also deletes its index records and pending work.

Creating or editing an itinerary saves the selected snapshot and queues
`itinerary_indexing` in the same transaction. The worker follows the message
stages and renders one document from the trip and itinerary names, known dates,
and ordered step text. BM25 and embeddings share that text. Resolved places are
linked through `itinerary_version_places` in the same publication transaction.
The API backfills missing jobs for selected versions at startup. Recall filters
to the selected version by ID before ranking across all three indexes.

Indexing and recall use the configured Ollama embedding model. Pull
`embeddinggemma` into the Ollama instance, or set `RETRIEVAL_EMBEDDING_MODEL` to
an installed model and configure its supported dimensions. Recall searches indexed
transcript messages using BM25, embeddings, and saved place links where the query
names a unique saved place. The current query is excluded from its own recall.

This release runs each queue sequentially in the API worker. Ideas use the shared
queue for quarantine and enrichment. Idea and media memory indexes, split text
chunks, and parallel indexing branches remain planned.
