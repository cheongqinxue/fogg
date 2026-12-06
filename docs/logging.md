# Agent logging

FOGG writes Python and Uvicorn application logs as JSON Lines to
`.data/logs/agent.jsonl`. The Docker agent mounts that same project directory, so the
file remains available after the container stops. Rotations keep one 5 MiB active file
and four backups (about 25 MiB total).

## Levels and events

- **Production:** general application logging starts at `WARNING`. `INFO` is reserved
  for the completed service startup/healthy event. The separate `AUDIT` level records
  backend mutations, sensitive account reads, and denied access.
- **Development:** `DEBUG` includes query-free HTTP arrival/completion events and
  ETL stage events for Ideas and message indexing. Tool diagnostics record only tool name, request
  account, duration, and outcome; trace payloads remain in LangGraph/Phoenix.
- **Backpressure:** each ETL worker warns once when its PGMQ queue reaches 20 outstanding deliveries.
  The warning rearms when the queue drops below the threshold. Configure the Ideas threshold
  and measurement interval with `IDEAS_QUEUE_WARN_THRESHOLD` and
  `IDEAS_QUEUE_CHECK_INTERVAL_SECONDS`.

Logs do not include HTTP bodies, query strings, credentials, captured page HTML, media
URLs, or generated captions. Audit events include the verified account ID where
available, method, route template, outcome, status, and request ID. They do not contain
the values read or written.

The bounded local file is useful for development and initial operations, but it is not
tamper-resistant. Production security audits that must survive host compromise or local
log rotation will need a separately protected append-only destination.

## Follow the file with colors

Install the FOGG JSONL format into lnav once, then open the log:

```sh
lnav -i scripts/lnav/fogg.json
lnav .data/logs/agent.jsonl
```

lnav follows appended records, colors levels and highlights security and Ideas events.
Use `/` to search, `:filter-in ideas\\.` to show only Ideas events, or `o`/`Shift+O`
to move between records sharing the same request or idea operation ID.

For raw JSON filtering, `jq` can select records by `level`, `event`, or nested `fields`.
