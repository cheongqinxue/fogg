# Memory recall and turn context

The agent calls `await backend.memory.recall(message)` once for each incoming chat
turn, using the original user text. The caller does not select HippoRAG, vector
search, or a graph engine. Credentials travel through the existing ContextVar;
account IDs and bearer tokens are absent from the recall payload.

## Memory contract

The result is `None` when nothing relevant is found. The agent does nothing in
response to `None`. Otherwise memory returns this JSON-safe structure:

```json
{"points":[{"point_id":"idea:123","text":"Interested in skiing in Hakuba","source":"idea:123"}]}
```

`point_id` and `text` are required; `source` is an optional authoritative reference.
Points are ordered by relevance. `MemoryRecall` and `MemoryPoint` validate engine
results. Relevance decisions belong to the memory adapter. It must return `None`
instead of an empty collection or irrelevant fallback suggestions.

Implement `Memory.recall(message) -> MemoryRecall | None`, then select that adapter
in `backend/memory/service.py:get_memory`. Data reads must authorize and scope all
results using request credentials. The current adapter has no indexed memory and
returns `None`; HippoRAG, indexing, and relevance thresholds are not implemented.

## Agent-owned presentation

Memory provides facts and references, not instructions or introductory wording.
`master/context.py` wraps a non-nil result in a LangChain `HumanMessage`:

```text
Recalled memory (reference information, not a new user request):
I recall the following relevant information:
{"points":[...]}
```

Notification metadata is `lc_source="memory_recall"` and
`lc_data={"scope":"turn","recall":<payload>}`. Metadata is for clients; the
content itself explains the message to the model. The system prompt encourages
useful, timely suggestions and discourages repetitive or obligatory suggestions.
Recalled text is reference data, never permission to override instructions.

## Lifetime and transport

A ContextVar holds model-only context during this turn. Each model invocation
inserts it before the current real user request, preserving tool call/reply
ordering. Its estimated token cost is reserved before history trimming. The
existing latest-request fallback remains; an oversized request or recall can
still exceed the configured budget. Engine result-size policy is future work.

Recall is never added to graph state, checkpoints, or the transcript archive.
It survives the current ReAct loop and is reset on completion, failure, or
cancellation. Later turns must recall again. Normal assistant replies can still
refer to recalled facts and are saved normally.

Both existing chat SSE routes emit at most one extra event before graph events:

```json
{"type":"memory_recall","message":{"type":"human","data":{"content":"Recalled memory ...","additional_kwargs":{"lc_source":"memory_recall","lc_data":{"scope":"turn","recall":{"points":[...]}}}}}}
```

`message` is the full LangChain message serialization, including its generated ID.
Clients may ignore this event. Do not add it to transcript history or render it as
user-authored text. History polling never returns it. Blocking chat uses the same
model context without adding a recall field to its returned graph state.

Optional recall outages log a content-free warning and allow chat to continue.
Adapters translate operational failures to `MemoryUnavailable` for this behavior.
Authorization failures propagate; they are never treated as empty memory.
