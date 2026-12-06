"""The Places resolver preserves ambiguity and handles provider outages."""

from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from backend.places import (
    GeocoderUnavailable,
    MultiPolygon,
    Place,
    PlaceCandidate,
    PlaceMention,
    PlaceResolution,
    Point,
    resolve_place,
)


@pytest.mark.unit
async def test_place_resolver_fails_over_after_transient_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A transient error advances to the next provider for the same mention."""
    monkeypatch.setattr("backend.places.service.find_saved_places", AsyncMock(return_value=()))
    first = Mock(find_candidates=AsyncMock(side_effect=GeocoderUnavailable()))
    place = PlaceCandidate(name="Hakuba", country_code="JP", provider="second")
    second = Mock(find_candidates=AsyncMock(return_value=(place,)))
    mention = PlaceMention(name="Hakuba", country_code="JP")

    result = await resolve_place(mention, (first, second))

    assert result.match == place
    second.find_candidates.assert_awaited_once_with(mention)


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
