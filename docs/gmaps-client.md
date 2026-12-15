# In-process Google Maps client (`gmaps`)

Each Google operation is a **request class** subclassing `GoogleMapRequest[TResponse]`. Build the model, then:

```python
from gmaps import PlacesTextSearchRequest

req = PlacesTextSearchRequest(
    field_mask="places.id,places.displayName",
    text_query="specialty coffee in Kyoto",
    page_size=10,
)
result = await req.call()
```

## Request classes

| Class | Google API |
|-------|------------|
| `PlacesTextSearchRequest` | Places text search |
| `PlacesSearchNearbyRequest` | Nearby search |
| `PlacesAutocompleteRequest` | Autocomplete |
| `PlacesGetRequest` | Place details |
| `RoutesComputeRoutesRequest` | Routes computeRoutes |
| `RoutesComputeRouteMatrixRequest` | Route matrix |
| `GeocodeAddressRequest` | Forward geocoding |

The agent checks its Redis response cache first. On a cache miss it forwards
the provider URL, headers and payload through the standalone gateway. The
gateway reserves quota before each upstream attempt. The agent retries
transient failures with bounded backoff. A gateway quota denial ends the
attempt sequence immediately.

See the [provider gateway](../gateway/README.md) for quota enforcement, billing
groups, and daily reports.

## Environment

Variables use **module namespaces** (see comments in `.env-template`).

| Variable | Module | Default |
|----------|--------|---------|
| `GOOGLE_MAPS_API_KEY` | — | (required for live calls) |
| `PROVIDER_GATEWAY_URL` | Gateway transport | Host debug defaults to `http://127.0.0.1:18084` |
| `GATEWAY_SERVICE_TOKEN` | Gateway transport | Read from local gateway settings by the launcher or provided by deployment |
| `GMAPS_CACHE_*` | `response_cache` | enabled, TTL 3600s |
| `GMAPS_REQUESTS_BASE_MAX_RETRIES` | `requests.base` | `5` (6 HTTP tries total) |
| `GMAPS_REQUESTS_BASE_RETRY_WAIT_INITIAL_SECONDS` | `requests.base` | `1` |
| `GMAPS_REQUESTS_BASE_RETRY_WAIT_MAX_SECONDS` | `requests.base` | `60` |

See `.env-template` for the full list.

## Domain alignment

FOGG **trip / itinerary / activity / place** concepts are not Google API object names. Mapping to Google **Place**, **Waypoint**, **Route**, and **RouteLeg**: **[google-maps-alignment.md](google-maps-alignment.md)**.
