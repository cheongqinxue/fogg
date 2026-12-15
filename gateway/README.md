# Travel Assistant provider gateway

Standalone Go service with a persistent Redis instance dedicated to provider
limits. App response caches stay on their own Redis. The gateway has two
routes and uses a pooled HTTP transport for upstream connections.

## Start locally

Use Go 1.25+ for local tests and Docker Compose for the standalone service.

```sh
./gateway/start.sh --init --build  # First setup only
./gateway/start.sh                # Subsequent starts
curl -fsS http://127.0.0.1:18084/healthz
```

Normal starts refuse to create missing quota storage or secrets. The Compose
project and container names are fixed, and the quota volume is external so
Compose teardown cannot delete it. The gateway and its Redis remain outside
the main app Compose project and have no automatic Docker restart policy.

The host debug launcher uses the loopback address by default. The app Compose
launcher connects only the agent container to the shared bridge and defaults
to `http://provider-gateway:8080`. Both launchers load the local service token
unless one is already provided. The gateway can remain down while the main
stack starts. Provider requests with a cache miss fail if the gateway is
unavailable.

Keep the two secrets across restarts. The quota secret produces stable HMAC
fingerprints for provider credentials. Rotating it changes the quota keys,
so migrate those counters before rotating it mid-period. The Compose service
binds to loopback and its Redis stays on the internal network. Use TLS for
non-loopback deployments and restrict callers to trusted services. Standalone
Go accepts `GATEWAY_TLS_CERT_FILE` and `GATEWAY_TLS_KEY_FILE`. In a deployed
network terminate TLS at the gateway or a trusted ingress.

| Setting | Purpose |
| --- | --- |
| `GATEWAY_PORT` | Local published port, default `18084`. For a standalone Go process, `GATEWAY_ADDR` controls the listen address. |
| `GATEWAY_SERVICE_TOKEN` | Internal bearer token. Provider tokens are passed separately inside the request. |
| `GATEWAY_QUOTA_SECRET` | Secret used to HMAC the provider and key. |
| `RATE_LIMIT_REDIS_URL` | Gateway's dedicated quota Redis. Compose defaults to local service `quota-redis`. |
| `GATEWAY_BILLING_GROUPS` | Optional JSON map from `provider:fingerprint` to an operator-assigned quota group. |
| `GATEWAY_WEB_BUDGETS` | Optional JSON object keyed by `tavily`, `exa`, or `firecrawl`. Each entry supplies `monthly_limit`, `search_units`, and `extract_units` as positive integers. Use this for the plan and request costs you actually have. |
| `GATEWAY_LOCAL_NOMINATIM_URL` | Optional trusted local Nominatim base URL. |
| `GMAPS_QUOTA_WARN_RATIO`, `GMAPS_QUOTA_WARN_REMAINING` | Google Maps warning thresholds per SKU and billing group. Defaults match the Python tracker at 80% used or 500 units remaining. |

## HTTP contract

`GET /healthz` verifies Redis connectivity. It does not call upstreams.

`POST /v1/forward` requires the internal bearer token in the outer
`Authorization` header and a JSON envelope of the following form.

```json
{
  "url": "https://places.googleapis.com/v1/places:searchText",
  "json": {"textQuery": "Otaru onsen", "pageSize": 10},
  "headers": {
    "X-Goog-Api-Key": "<provider-key>",
    "X-Goog-FieldMask": "places.displayName,places.location"
  }
}
```

Supply the full provider URL, including query parameters. Use `"json": null`
for upstream GET operations. The registry chooses the upstream HTTP method
and limits URL, query, payload and header options to the supported adapters.
Response status and body stream back from the upstream. The gateway does
not follow redirects.

Supported operations are Places Text Search, Nearby Search, Autocomplete,
and Details, Routes Compute and Matrix, Google Geocoding, Tavily Search and
Extract, Exa Search and Contents, Firecrawl Search and Scrape, and public
or configured local Nominatim Search. Self-hosted Photon has no implemented
agent adapter today.

## Quota behavior

- A single Redis operation reserves an attempt before forwarding. When a
  request draws on a billing group, the same Redis operation checks and
  updates both its credential and billing-group counters.
- Google uses the repository's SKU limits and Pacific billing month. It
  records the same units in both the monthly counters and Pacific-day
  counters, at credential and billing-group scope. Daily counters are for
  reconciliation. The monthly counters enforce the cap.
  Requests sharing a Cloud Billing account must share one group. All unmapped
  Google credentials share the same conservative default group. Configure
  every key for a billing account together if using an explicit group.
  Fingerprints are the hex-encoded HMAC-SHA-256 of the provider name, a
  zero byte, and the raw provider key, using `GATEWAY_QUOTA_SECRET`.
- Web budgets use an operator-configured allowance and request cost for the
  current adapter operations, with a UTC calendar month. A provider without
  a configured budget is rejected. Configure billing groups for keys sharing
  one allowance. These are local reservations, so include any usage outside
  this gateway when setting the available budget.
- Public Nominatim uses one shared 1.1-second slot. The caller supplies an
  identifying User-Agent. A configured local Nominatim is forwarded without
  that public rate limit.
- Exhausted quotas return HTTP 429 with `resource_exhausted` and
  `Retry-After`. Redis failure returns HTTP 503 with `quota_unavailable`
  for quota-protected operations. Google Maps refunds both counters when
  the client fails before acquiring an upstream connection. Provider HTTP
  errors and ambiguous failures retain the reservation.
- Redis has a dedicated persistent volume with AOF fsync on each write
  and no eviction. Monthly counters expire 35 days after their billing period
  closes. Provider keys are only used in transit. Redis sees
  fingerprints and counters, and the gateway does not log keys or bodies.

The agent forwards supported provider calls through `PROVIDER_GATEWAY_URL`. Before enabling live traffic on an existing deployment, account for any usage already accrued in the current billing period. For a private Nominatim, configure the same base URL in the agent and gateway settings. The base must be reachable from the gateway container.

## Reconcile Google Maps usage

Export gateway counts per SKU for a Pacific billing day and billing group.
Use the billing export comparison described in
[`docs/google-maps-quota-safety.md`](../docs/google-maps-quota-safety.md).

```sh
docker compose --env-file .data/gateway/service.env -f gateway/compose.yaml \
  exec -T gateway /gateway report --day YYYY-MM-DD --billing-group default
```

The gateway report reads its dedicated Redis. The Python report still reads
the direct client's Redis. Include both sources when they cover the same
billing day. If importing prior usage, avoid counting the imported traffic twice.

## Test

```sh
cd gateway
go test -race ./...
go vet ./...
go test -run '^$' -bench '^BenchmarkRoundTrip$' -benchtime=1500x -count=3
```

Tests use local HTTP fixtures. When `redis-server` is available, tests also
start Redis on a disposable Unix socket and test concurrent reservation
against a shared allowance. They use no live provider credentials.
The Google billing cases in `testdata/google_billing.json` are also checked
by `agent/tests/test_gateway_billing_parity.py` against the Python requests.
The benchmark measures direct and proxied loopback HTTP at 100 concurrent
callers and includes Redis persistence in the gateway path.
