# Memory recall and turn context

The agent calls `await backend.memory.recall(state)` once for each incoming chat
turn, using the latest user message in the supplied agent state. The caller does not select HippoRAG, vector
search, or a graph engine. Credentials travel through the existing ContextVar;
account IDs and bearer tokens are absent from the recall payload.

## Memory contract

Recall returns `None` when it finds no matching material. Otherwise it returns a
typed `MemoryRecall` with these sections:

| Section | Contents |
| --- | --- |
| `messages` | Up to three ranked snippets. Each includes the hit turn and its immediate previous and next turns when available. A turn pairs a user message with its first user-facing assistant reply before the next user message. |
| `ideas` | Up to three ready ideas ranked by saved place links and lexical matches on title, caption, and enriched location. |
| `places` | Saved place links, saved names found in the returned text, and unresolved locations recorded by message or idea enrichment. |
| `trips` and `itineraries` | Reserved sections. Both values are null until those sources are implemented. |

Tool calls, tool results, and notifications are excluded. Snippets omit the current
query and later messages. A turn without an assistant reply contains only the user
excerpt. Message search uses BM25, Ollama embeddings, and saved place links.

`MemoryRecall.to_agent_text()` formats the sections as readable text.
`model_dump(mode="json")` produces the structured payload for clients. Data reads
verify the account from request credentials.

## Agent-owned presentation

Memory provides facts and references, not instructions or introductory wording.
`api/routes/chat_handlers.py` wraps a non-nil result in a LangChain `HumanMessage`:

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
Not implemented yet.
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
still exceed the configured budget.

Recall is never added to graph state, checkpoints, or the transcript archive.
It survives the current ReAct loop and is reset on completion, failure, or
cancellation. Later turns must recall again. Normal assistant replies can still
refer to recalled facts and are saved normally.

Both existing chat SSE routes emit at most one extra event before graph events:

```json
{"type":"memory_recall","message":{"type":"human","data":{"content":"Recalled memory ...","additional_kwargs":{"lc_source":"memory_recall","lc_data":{"scope":"turn","recall":{"messages":[],"ideas":[],"places":[],"trips":null,"itineraries":null}}}}}}
```

`message` is the full LangChain message serialization, including its generated ID.
Clients may ignore this event. Do not add it to transcript history or render it as
user-authored text. History polling never returns it.

Optional recall outages log a content-free warning and allow chat to continue.
Adapters translate operational failures to `MemoryUnavailable` for this behavior.
Authorization failures propagate; they are never treated as empty memory.
