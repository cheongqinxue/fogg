# Memory recall and turn context

The graph calls `await backend.memory.recall(state)` once at the start of each
authenticated chat turn. It uses the latest user message and the full checkpointed
conversation. Storage reads use the verified account from request context.

## Memory contract

Recall can return new evidence, progress from checking place links, or both. If
neither is available, it returns `None`. The evidence is a typed `MemoryRecall`.

| Section | Contents |
| --- | --- |
| `messages` | Up to three ranked snippets. Each includes the hit turn and its immediate previous and next turns when available. A turn pairs a user message with its first user-facing assistant reply before the next user message. |
| `ideas` | Up to three ready ideas ranked by saved place links and lexical matches on title, caption, and enriched location. |
| `places` | Saved place links, saved names found in the returned text, and unresolved locations recorded by message or idea enrichment. An idea contributes its extracted location only if it has no saved place link. |
| `trips` | Reserved. Trip records are not yet retrieved independently. |
| `itineraries` | Up to three selected itinerary versions ranked by BM25, exact vector similarity, and linked places. Each includes dates, the version ID, and a preview of up to eight steps. |

The Ideas worker records `enrichment_result.location_place_id` when it publishes a
resolved place. Recall reads the account-scoped `idea_places` link, which also
covers ideas saved before the enrichment field was added.

Message search uses BM25, Ollama embeddings, and saved place links. The same
lookup checks `message_places` for prior checkpoint messages. Newly committed
links become geographic targets, and their source messages are excluded from the
results. The checkpoint tracks which links were searched successfully, including
searches that found no evidence.

All three itinerary searches restrict their candidates to the trip's selected
version before ranking. Text search in Postgres covers a version until the worker
publishes its indexes. Old embeddings can remain stored for previous versions.

Earlier recall notifications provide the IDs of messages, ideas, places, and itinerary versions
already shown. Recall excludes these before selecting results. Snippets can omit
individual excerpts already shown in an overlapping snippet. Tool calls, tool
results, and notifications are excluded from snippets.

## Agent presentation

The graph's recall node wraps the evidence in a LangChain `HumanMessage`.

```text
Recalled memory (reference information, not a new user request):
I recall the following relevant information:
## Message snippets
…
## Ideas
…
## Places
…
## Trips
Not implemented yet.
## Itineraries
…
```

The notification carries `lc_source="memory_recall"` and typed `lc_data` with
the triggering message ID and the structured evidence, including its source IDs.
Its text is reference material for the answering model.

## Lifetime and transport

Recall messages are part of the LangGraph checkpoint and follow normal prompt
trimming. Deduplication reads the checkpoint before trimming. Recall progress
and messages are cleared with the rest of the checkpoint. The transcript archive
excludes recall notifications, including during checkpoint backfill.

Both chat SSE routes emit at most one new `memory_recall` event per turn.

```json
{"type":"memory_recall","message":{"type":"human","data":{"content":"Recalled memory ...","additional_kwargs":{"lc_source":"memory_recall","lc_data":{"scope":"checkpoint","source_message_id":"message-id","recall":{"messages":[],"ideas":[],"places":[],"trips":null,"itineraries":[]}}}}}}
```

`message` is the full LangChain message serialization. Clients may ignore the
event. History polling does not return it.

Recall outages log a content-free warning and allow chat to continue. Failed
lookups leave place links eligible for a later turn. Authorization failures
propagate.
