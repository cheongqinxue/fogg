"""Geocoding provider integration with mocked transport and quota state."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

from gmaps.errors import GoogleMapsApiError

import fakeredis.aioredis
import httpx
import pytest
from backend.places import GeocoderUnavailable, PlaceMention, resolve_place
from backend.places.providers import google_maps, nominatim
from backend.places.providers.photon import LocalPhotonGeocoder
from gmaps import GeocodeAddressRequest

pytestmark = pytest.mark.unit


async def test_public_nominatim_caches_and_surfaces_gateway_rate_limit(monkeypatch):
    """Same-query hits skip the gateway and a fresh query sees its shared rate limit."""
    calls: list[httpx.Request] = []

    async def respond(url, *, params, headers, timeout):
        calls.append(httpx.Request("GET", url, params=params, headers=headers))
        if len(calls) > 1:
            return httpx.Response(429)
        return httpx.Response(
            200,
            request=calls[-1],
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
    monkeypatch.setattr(nominatim, "forward_provider_request", respond)
    async with fakeredis.aioredis.FakeRedis(decode_responses=True) as redis:
        monkeypatch.setattr(nominatim, "get_async_redis_client", lambda _: redis)
        mention = PlaceMention(name="Hakuba", country_code="JP")
        first = await nominatim.PublicNominatimGeocoder().find_candidates(mention)
        assert await nominatim.PublicNominatimGeocoder().find_candidates(mention) == first
        with pytest.raises(GeocoderUnavailable, match="rate limited"):
            await nominatim.PublicNominatimGeocoder().find_candidates(PlaceMention(name="Nagano"))
    assert len(calls) == 2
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


async def test_google_geocoding_passes_address_and_returns_quota_error(monkeypatch):
    """The gateway is the only admission path for Google Geocoding."""
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "fixture-key")
    send = AsyncMock(
        return_value=httpx.Response(
            429,
            request=httpx.Request("POST", "http://gateway.test/v1/forward"),
            headers={"X-Provider-Gateway-Error": "resource_exhausted"},
            json={"code": "resource_exhausted"},
        )
    )
    monkeypatch.setattr("gmaps.requests.geocoding.forward_provider_request", send)
    with pytest.raises(GoogleMapsApiError, match="quota exhausted"):
        await GeocodeAddressRequest(address="Hakuba, Japan", country_code="JP").call()
    send.assert_awaited_once()
    assert send.await_args.args == (
        "https://geocode.googleapis.com/v4/geocode/address/Hakuba%2C%20Japan",
    )
    assert send.await_args.kwargs["params"] == {"regionCode": "JP"}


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
