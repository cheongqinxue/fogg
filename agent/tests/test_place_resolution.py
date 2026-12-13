"""The Places resolver preserves ambiguity and handles provider outages."""

from functools import partial
from unittest.mock import AsyncMock, Mock, call
from uuid import uuid4

import pytest
from backend.database import get_pool
from backend.places import (
    GeocoderUnavailable,
    LocalNominatimGeocoder,
    MultiPolygon,
    Place,
    PlaceCandidate,
    PlaceLinkContext,
    PlaceMention,
    PlaceResolution,
    Point,
    find_saved_places,
    resolve_place,
    save_place,
    service,
)
from backend.places.protocol import GeocoderRateLimited
from backend.places.providers import nominatim


@pytest.mark.integration
async def test_saved_aliases_are_exact_account_scoped_and_can_be_ambiguous(
    isolated_storage_account, authenticated_storage_session
) -> None:
    candidate = PlaceCandidate(
        name="善光寺",
        country_code="JP",
        provider="nominatim_local",
        provider_place_id="way:123",
    )
    temple = await save_place(candidate)
    enriched = candidate.model_copy(update={"aliases": ("Zenkōji Temple", "ZENKŌJI   TEMPLE")})
    assert await save_place(enriched) == temple
    assert await save_place(enriched) == temple

    alias = PlaceMention(name="ZENKO\u0304JI   TEMPLE")
    assert await find_saved_places(alias) == (temple,)
    assert await find_saved_places(PlaceMention(name="善光寺")) == (temple,)
    assert await find_saved_places(PlaceMention(name="Zenkoji Temple")) == ()
    async with get_pool().connection() as conn:
        cursor = await conn.execute(
            "SELECT alias FROM place_aliases WHERE account_id = %s AND place_id = %s",
            (isolated_storage_account, temple.place_id),
        )
        assert await cursor.fetchall() == [{"alias": "Zenkōji Temple"}]

    other_place = await save_place(
        PlaceCandidate(
            name="A different temple",
            country_code="US",
            provider="fixture",
            aliases=("Zenkōji Temple",),
        ),
    )
    assert {place.place_id for place in await find_saved_places(alias)} == {
        temple.place_id,
        other_place.place_id,
    }
    assert await find_saved_places(alias.model_copy(update={"country_code": "JP"})) == (temple,)
    async with get_pool().connection() as conn:
        cursor = await conn.execute("INSERT INTO users DEFAULT VALUES RETURNING account_id")
        other_account = (await cursor.fetchone())["account_id"]
    await authenticated_storage_session(other_account)
    assert await find_saved_places(alias) == ()


@pytest.mark.unit
@pytest.mark.parametrize("failure", [GeocoderUnavailable, GeocoderRateLimited])
async def test_place_resolver_fails_over_after_transient_error(
    monkeypatch: pytest.MonkeyPatch, failure: type[GeocoderUnavailable]
) -> None:
    """A transient error advances to the next provider for the same mention."""
    monkeypatch.setattr("backend.places.service.find_saved_places", AsyncMock(return_value=()))
    first = Mock(find_candidates=AsyncMock(side_effect=failure()))
    place = PlaceCandidate(name="Hakuba", country_code="JP", provider="second")
    second = Mock(find_candidates=AsyncMock(return_value=(place,)))
    mention = PlaceMention(name="Hakuba", country_code="JP")

    result = await resolve_place(mention, (first, second))

    assert result.match == place
    first.find_candidates.assert_awaited_once_with(mention)
    second.find_candidates.assert_awaited_once_with(mention)


@pytest.mark.unit
@pytest.mark.parametrize("retry_succeeds", [True, False])
async def test_place_resolver_retries_rate_limited_chain_after_fallbacks(
    monkeypatch: pytest.MonkeyPatch, retry_succeeds: bool
) -> None:
    """Try each provider before waiting, then retry the whole chain once."""
    monkeypatch.setattr(service, "find_saved_places", AsyncMock(return_value=()))
    mention = PlaceMention(name="Hakuba")
    place = PlaceCandidate(name="Hakuba", provider="fallback")
    calls = Mock()
    calls.first = AsyncMock(side_effect=[GeocoderRateLimited(), GeocoderRateLimited()])
    calls.second = AsyncMock(
        side_effect=[GeocoderUnavailable(), (place,) if retry_succeeds else ()]
    )
    calls.sleep = AsyncMock()
    monkeypatch.setattr(service, "AsyncRetrying", partial(service.AsyncRetrying, sleep=calls.sleep))
    providers = (Mock(find_candidates=calls.first), Mock(find_candidates=calls.second))

    if retry_succeeds:
        assert (await resolve_place(mention, providers)).match == place
    else:
        with pytest.raises(GeocoderUnavailable):
            await resolve_place(mention, providers)

    (delay,), _ = calls.sleep.await_args
    assert 1.1 <= delay <= 1.2
    assert calls.mock_calls == [
        call.first(mention),
        call.second(mention),
        call.sleep(delay),
        call.first(mention),
        call.second(mention),
    ]


async def test_place_resolver_reuses_qualified_saved_place(monkeypatch: pytest.MonkeyPatch) -> None:
    """An exact, qualified match uses the saved geography without calling a geocoder."""
    saved = Place(
        account_id=uuid4(),
        place_id=uuid4(),
        name="Hakuba",
        country_code="JP",
        provider="fixture",
        point_geometry=Point(coordinates=(137.86, 36.70)),
    )
    monkeypatch.setattr(
        "backend.places.service.find_saved_places", AsyncMock(return_value=(saved,))
    )
    geocoder = Mock(find_candidates=AsyncMock())

    result = await resolve_place(
        PlaceMention(name="Hakuba", country_code="JP"), (geocoder,), require_country_match=True
    )

    assert result.match == saved
    geocoder.find_candidates.assert_not_awaited()


@pytest.mark.unit
async def test_place_resolver_keeps_ambiguity(monkeypatch: pytest.MonkeyPatch) -> None:
    """An ambiguous result does not turn into a single guess from a later provider."""
    monkeypatch.setattr("backend.places.service.find_saved_places", AsyncMock(return_value=()))
    candidates = (
        PlaceCandidate(name="Nagano", kind="city", provider="first"),
        PlaceCandidate(name="Nagano", kind="prefecture", provider="first"),
    )
    first = Mock(find_candidates=AsyncMock(return_value=candidates))
    second = Mock(find_candidates=AsyncMock())

    result = await resolve_place(PlaceMention(name="Nagano"), (first, second))

    assert result.candidates == candidates
    assert result.match is None
    second.find_candidates.assert_not_awaited()


@pytest.mark.parametrize(
    ("single_candidate", "select_match"), [(False, True), (False, False), (True, False)]
)
async def test_contextual_linking_uses_provider_candidates(
    monkeypatch: pytest.MonkeyPatch, single_candidate: bool, select_match: bool
) -> None:
    """Even a single geocoder candidate can be rejected using the message context."""
    monkeypatch.setenv("GEOLM_ENABLED", "true")
    monkeypatch.setattr("backend.places.service.find_saved_places", AsyncMock(return_value=()))
    paris_france = PlaceCandidate(
        name="Paris",
        country_code="FR",
        provider="nominatim_public",
        provider_place_id="relation:7444",
        point=Point(coordinates=(2.35, 48.86)),
    )
    paris_texas = PlaceCandidate(
        name="Paris",
        country_code="US",
        parent_region="Texas",
        provider="nominatim_public",
        provider_place_id="relation:115357",
        point=Point(coordinates=(-95.56, 33.66)),
    )
    candidates = (paris_france,) if single_candidate else (paris_france, paris_texas)
    expected = paris_texas if select_match else None
    provider = Mock(find_candidates=AsyncMock(return_value=candidates))
    rank = AsyncMock(return_value=PlaceResolution(candidates=(expected,) if expected else ()))
    monkeypatch.setattr("backend.places.service.rank_candidates", rank)
    mention = PlaceMention(name="Paris")
    context = PlaceLinkContext(current="On our road trip through Texas, can we stop in Paris?")

    result = await resolve_place(mention, (provider,), context=context)

    assert result.match == expected
    provider.find_candidates.assert_awaited_once_with(mention)
    rank.assert_awaited_once_with(context, mention, candidates)


async def test_contextual_linking_ranks_saved_matches_before_calling_geocoder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Saved candidates go through the same contextual ranker."""
    monkeypatch.setenv("GEOLM_ENABLED", "true")
    account_id = uuid4()
    saved = tuple(
        Place(
            name="Paris",
            country_code=country,
            provider="fixture",
            account_id=account_id,
            place_id=uuid4(),
        )
        for country in ("FR", "US")
    )
    monkeypatch.setattr("backend.places.service.find_saved_places", AsyncMock(return_value=saved))
    rank = AsyncMock(return_value=PlaceResolution(candidates=(saved[1],)))
    monkeypatch.setattr("backend.places.service.rank_candidates", rank)
    provider = Mock(find_candidates=AsyncMock())
    mention = PlaceMention(name="Paris")
    context = PlaceLinkContext(current="Can we visit Paris on our road trip through Texas?")

    result = await resolve_place(mention, (provider,), context=context)

    assert result.match == saved[1]
    rank.assert_awaited_once_with(context, mention, saved)
    provider.find_candidates.assert_not_awaited()


async def test_local_nominatim_refuses_public_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """Background geocoding cannot opt into the public endpoint via the local adapter."""
    monkeypatch.setenv("NOMINATIM_LOCAL_BASE_URL", "https://nominatim.openstreetmap.org")
    monkeypatch.setenv("NOMINATIM_PUBLIC_USER_AGENT", "Offline unit test")
    find = AsyncMock()
    monkeypatch.setattr(nominatim, "_find_candidates", find)

    assert await LocalNominatimGeocoder().find_candidates(PlaceMention(name="Hakuba")) == ()
    find.assert_not_awaited()


async def test_local_nominatim_uses_its_own_endpoint_and_provenance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The private server does not consume the public service rate limit."""
    monkeypatch.setenv("NOMINATIM_LOCAL_BASE_URL", "http://nominatim.internal/")
    monkeypatch.setenv("NOMINATIM_PUBLIC_USER_AGENT", "Offline unit test")
    mention = PlaceMention(name="Hakuba", country_code="JP")
    candidate = PlaceCandidate(name="Hakuba", country_code="JP", provider="nominatim_local")
    find = AsyncMock(return_value=(candidate,))
    monkeypatch.setattr(nominatim, "_find_candidates", find)

    assert await LocalNominatimGeocoder().find_candidates(mention) == (candidate,)
    find.assert_awaited_once()
    assert find.await_args.args == (mention,)
    assert find.await_args.kwargs["endpoint"] == "http://nominatim.internal/search"
    assert find.await_args.kwargs["provider"] == "nominatim_local"
    assert find.await_args.kwargs["rate_key"] is None


@pytest.mark.unit
def test_place_resolution_round_trip_preserves_record_and_candidate_types() -> None:
    """Canonical records and provider candidates keep their distinct fields."""
    record = Place(
        account_id=uuid4(),
        place_id=uuid4(),
        name="Hakuba",
        country_code="JP",
        provider="google",
        provider_place_id="record-1",
        description="Saved destination",
        point_geometry=Point(coordinates=(137.861, 36.698)),
    )
    candidate = PlaceCandidate(
        name="Hakuba",
        country_code="JP",
        provider="osm",
        provider_place_id="candidate-1",
        point=Point(coordinates=(137.862, 36.699)),
    )
    resolution = PlaceResolution(candidates=(record, candidate))

    restored = PlaceResolution.model_validate(resolution.model_dump(mode="json"))

    assert type(restored.candidates[0]) is Place
    assert restored.candidates[0] == record
    assert restored.candidates[0].point_geometry == record.point_geometry
    assert type(restored.candidates[1]) is PlaceCandidate
    assert restored.candidates[1] == candidate
    assert restored.candidates[1].point == candidate.point


@pytest.mark.unit
def test_place_record_preserves_multipolygon_geojson() -> None:
    """The persisted boundary shape remains GeoJSON MultiPolygon."""
    boundary = MultiPolygon(
        coordinates=(
            (
                (
                    (137.0, 36.0),
                    (138.0, 36.0),
                    (138.0, 37.0),
                    (137.0, 36.0),
                ),
            ),
        )
    )
    place = Place(
        account_id=uuid4(),
        place_id=uuid4(),
        name="Hakuba",
        provider="osm",
        boundary_geometry=boundary,
    )

    restored = Place.model_validate(place.model_dump(mode="json"))

    assert type(restored.boundary_geometry) is MultiPolygon
    assert restored.boundary_geometry == boundary
