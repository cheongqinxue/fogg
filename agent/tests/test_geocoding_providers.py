"""Geocoding provider integration with mocked transport and quota state."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import fakeredis.aioredis
import httpx
import pytest
from backend.places import GeocoderUnavailable, PlaceMention, resolve_place
from backend.places.providers import google_maps, nominatim
from backend.places.providers.photon import LocalPhotonGeocoder
from gmaps import GeocodeAddressRequest, GmapsQuotaExceededError, QuotaReservationUnavailable
from gmaps.quota.types import BillableEvent
from redis.exceptions import ConnectionError as RedisConnectionError

pytestmark = pytest.mark.unit


async def test_public_nominatim_caches_and_limits_across_instances(monkeypatch):
    """Same-query hits are cached and a fresh query shares the app-wide request slot."""
    client_type = httpx.AsyncClient
    calls: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(
            200,
            json=[
                {
                    "name": "Hakuba",
                    "namedetails": {
                        "name": "Hakuba",
                        "name:ja": "白馬村",
                        "alt_name:ja": "白馬村",
                        "official_name:en": " Hakuba Village ",
                    },
                    "osm_type": "relation",
                    "osm_id": 456,
                    "addresstype": "village",
                    "address": {"country_code": "jp", "state": "Nagano"},
                    "lon": "137.85",
                    "lat": "36.70",
                    "geojson": {
                        "type": "Polygon",
                        "coordinates": [[[137, 36], [138, 36], [138, 37], [137, 36]]],
                    },
                }
            ],
        )

    monkeypatch.setattr(
        nominatim,
        "get_settings",
        lambda: SimpleNamespace(
            nominatim_public_user_agent="FOGG test (https://example.test/contact)",
            nominatim_public_base_url="https://nominatim.example.test",
            redis_url="redis://example.test",
        ),
    )
    monkeypatch.setattr(
        nominatim.httpx,
        "AsyncClient",
        lambda **options: client_type(transport=httpx.MockTransport(respond), **options),
    )
    async with fakeredis.aioredis.FakeRedis(decode_responses=True) as redis:
        monkeypatch.setattr(nominatim, "get_async_redis_client", lambda _: redis)
        mention = PlaceMention(name="Hakuba", country_code="JP")
        first = await nominatim.PublicNominatimGeocoder().find_candidates(mention)
        assert await nominatim.PublicNominatimGeocoder().find_candidates(mention) == first
        with pytest.raises(GeocoderUnavailable, match="rate limited"):
            await nominatim.PublicNominatimGeocoder().find_candidates(PlaceMention(name="Nagano"))
    assert len(calls) == 1
    assert calls[0].headers["user-agent"].startswith("FOGG test")
    assert calls[0].url.params["countrycodes"] == "jp"
    assert calls[0].url.params["namedetails"] == "1"
    assert first[0].aliases == ("白馬村", "Hakuba Village")
    assert first[0].provider_place_id == "relation:456"
    assert first[0].boundary is not None
    assert first[0].kind == "locality"


async def test_default_resolver_does_not_send_background_lookups_to_public_nominatim(monkeypatch):
    """Public Nominatim runs on the default chain only when the caller allows it."""
    monkeypatch.setattr("backend.places.service.find_saved_places", AsyncMock(return_value=()))
    public = AsyncMock(return_value=())
    google = AsyncMock(return_value=())
    monkeypatch.setattr(nominatim.PublicNominatimGeocoder, "find_candidates", public)
    monkeypatch.setattr(google_maps.GoogleMapsGeocoder, "find_candidates", google)
    mention = PlaceMention(name="Hakuba")
    await resolve_place(mention)
    public.assert_not_awaited()
    google.assert_awaited_once_with(mention)
    await resolve_place(mention, allow_public_nominatim=True)
    public.assert_awaited_once_with(mention)


async def test_google_maps_geocoding_starts_off_and_uses_maps_request_when_enabled(monkeypatch):
    """Opt-in is checked on each lookup using the account's stored preference."""
    overrides = AsyncMock(return_value={})
    monkeypatch.setattr(google_maps, "get_tool_active_overrides", overrides)
    call = AsyncMock(
        return_value={
            "results": [
                {
                    "placeId": "example-id",
                    "location": {"longitude": 137.85, "latitude": 36.70},
                    "types": ["locality"],
                    "addressComponents": [
                        {"longText": "Hakuba", "types": ["locality"]},
                        {"longText": "Japan", "shortText": "JP", "types": ["country"]},
                    ],
                }
            ]
        }
    )
    monkeypatch.setattr(GeocodeAddressRequest, "call", call)
    provider = google_maps.GoogleMapsGeocoder()
    mention = PlaceMention(name="Hakuba", country_code="JP")
    assert await provider.find_candidates(mention) == ()
    call.assert_not_awaited()
    overrides.return_value = {google_maps.GOOGLE_MAPS_GEOCODING: True}
    result = await provider.find_candidates(mention)
    call.assert_awaited_once()
    assert result[0].provider_place_id == "example-id"
    assert result[0].point.coordinates == (137.85, 36.70)


@pytest.mark.parametrize(
    ("reservation_error", "expected_error"),
    [
        (RedisConnectionError(), QuotaReservationUnavailable),
        (
            GmapsQuotaExceededError(
                "cap reached", sku="geocoding", used=10_000, cap=10_000, units_requested=1
            ),
            GmapsQuotaExceededError,
        ),
    ],
)
async def test_google_geocoding_blocks_http_without_a_quota_reservation(
    monkeypatch, reservation_error, expected_error
):
    """Geocoding enforces its cap even when the other Maps APIs are configured to fail open."""
    monkeypatch.setenv("GMAPS_QUOTA_TRACKING", "false")
    monkeypatch.setenv("GMAPS_QUOTA_ENFORCE", "false")
    reserve = AsyncMock(side_effect=reservation_error)
    monkeypatch.setattr(
        "gmaps.requests.base.get_usage_store", lambda: SimpleNamespace(try_reserve=reserve)
    )
    request_http = AsyncMock()
    monkeypatch.setattr(GeocodeAddressRequest, "_do_http", request_http)
    with pytest.raises(expected_error):
        await GeocodeAddressRequest(address="Hakuba").call()
    reserve.assert_awaited_once()
    assert reserve.await_args.args[0] == [BillableEvent(sku="geocoding", units=1)]
    request_http.assert_not_awaited()


async def test_local_nominatim_without_endpoint_returns_no_candidates(monkeypatch):
    """The local provider is disabled until an endpoint is configured."""
    monkeypatch.setenv("NOMINATIM_LOCAL_BASE_URL", "")
    assert (
        await nominatim.LocalNominatimGeocoder().find_candidates(PlaceMention(name="Hakuba")) == ()
    )


async def test_local_photon_is_an_explicit_stub():
    """The reserved Photon geocoder reports its implementation status."""
    with pytest.raises(NotImplementedError):
        await LocalPhotonGeocoder().find_candidates(PlaceMention(name="Hakuba"))
