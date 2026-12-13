"""Ideas place adjudication is constrained to sourced candidates."""

from unittest.mock import AsyncMock, Mock

import pytest
from backend.ideas import IdeaEnrichment, IdeaEnrichmentResult
from backend.ideas.worker import _resolve_idea_place
from backend.places import GeocoderUnavailable, PlaceCandidate, PlaceMention

pytestmark = pytest.mark.unit


@pytest.fixture
def mention() -> PlaceMention:
    return PlaceMention(
        name="Zenkōji Temple", country_code="JP", parent_region="Nagano", kind="temple"
    )


def _candidate(name: str = "善光寺") -> PlaceCandidate:
    return PlaceCandidate(
        name=name,
        country_code="JP",
        parent_region="長野市",
        kind="place_of_worship",
        provider="nominatim_public",
        provider_place_id="way:10001",
    )


def _judge(monkeypatch: pytest.MonkeyPatch, candidate_id: str | None) -> Mock:
    model = Mock(
        ainvoke=AsyncMock(return_value=type("Choice", (), {"candidate_id": candidate_id})())
    )
    structured = Mock()
    structured.with_structured_output.return_value = model
    monkeypatch.setattr("backend.ideas.worker.create_chat_model", lambda **_: structured)
    return model


def test_resolution_schema_reads_legacy_ambiguous_as_not_found() -> None:
    assert {"location_resolution", "location_place_id"}.isdisjoint(
        IdeaEnrichment.model_json_schema()["properties"]
    )
    legacy = IdeaEnrichmentResult(caption="Temple", location_resolution="not_found")
    assert (
        IdeaEnrichmentResult.model_validate(
            {**legacy.model_dump(), "location_resolution": "ambiguous"}
        ).location_resolution
        == "not_found"
    )


async def test_judge_selects_cross_language_match_including_single_candidate(
    mention: PlaceMention, monkeypatch: pytest.MonkeyPatch
) -> None:
    candidate = _candidate().model_copy(update={"aliases": ("Zenkō-ji",)})
    monkeypatch.setattr("backend.ideas.worker.find_saved_places", AsyncMock(return_value=()))
    monkeypatch.setattr(
        "backend.ideas.worker.get_settings",
        lambda: Mock(
            geolm_enabled=True,
            ideas_public_nominatim_enabled=True,
            nominatim_public_user_agent="UAT",
        ),
    )
    provider = Mock(find_candidates=AsyncMock(return_value=(candidate,)))
    monkeypatch.setattr("backend.ideas.worker.PublicNominatimGeocoder", lambda: provider)
    model = _judge(monkeypatch, "c0")

    resolution = await _resolve_idea_place(mention)

    assert resolution.candidates == (candidate,)
    provider.find_candidates.assert_awaited_once_with(mention.model_copy(update={"kind": None}))
    model.ainvoke.assert_awaited_once()
    prompt = model.ainvoke.await_args.args[0][1].content
    assert "Zenkōji Temple" in prompt and "善光寺" in prompt
    assert '"aliases": ["Zenkō-ji"]' in prompt


async def test_judge_can_reject_single_wrong_candidate(
    mention: PlaceMention, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("backend.ideas.worker.find_saved_places", AsyncMock(return_value=()))
    monkeypatch.setattr(
        "backend.ideas.worker.get_settings",
        lambda: Mock(
            geolm_enabled=True,
            ideas_public_nominatim_enabled=True,
            nominatim_public_user_agent="UAT",
        ),
    )
    monkeypatch.setattr(
        "backend.ideas.worker.PublicNominatimGeocoder",
        lambda: Mock(find_candidates=AsyncMock(return_value=(_candidate("Different Temple"),))),
    )
    _judge(monkeypatch, None)

    assert not (await _resolve_idea_place(mention)).candidates


async def test_unknown_judge_id_is_unresolved(
    mention: PlaceMention, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("backend.ideas.worker.find_saved_places", AsyncMock(return_value=()))
    monkeypatch.setattr(
        "backend.ideas.worker.get_settings",
        lambda: Mock(
            geolm_enabled=True,
            ideas_public_nominatim_enabled=True,
            nominatim_public_user_agent="UAT",
        ),
    )
    monkeypatch.setattr(
        "backend.ideas.worker.PublicNominatimGeocoder",
        lambda: Mock(find_candidates=AsyncMock(return_value=(_candidate(),))),
    )
    _judge(monkeypatch, "invented")

    assert not (await _resolve_idea_place(mention)).candidates


async def test_country_and_stable_id_are_hard_candidate_requirements(
    mention: PlaceMention, monkeypatch: pytest.MonkeyPatch
) -> None:
    candidates = (
        _candidate().model_copy(update={"country_code": "US", "provider_place_id": "way:2"}),
        _candidate().model_copy(update={"provider_place_id": None}),
    )
    monkeypatch.setattr("backend.ideas.worker.find_saved_places", AsyncMock(return_value=()))
    monkeypatch.setattr(
        "backend.ideas.worker.get_settings",
        lambda: Mock(
            geolm_enabled=True,
            ideas_public_nominatim_enabled=True,
            nominatim_public_user_agent="UAT",
        ),
    )
    monkeypatch.setattr(
        "backend.ideas.worker.PublicNominatimGeocoder",
        lambda: Mock(find_candidates=AsyncMock(return_value=candidates)),
    )
    model = _judge(monkeypatch, "c0")

    assert not (await _resolve_idea_place(mention)).candidates
    model.ainvoke.assert_not_awaited()


async def test_place_resolution_retries_transient_provider_failure(
    mention: PlaceMention, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("backend.ideas.worker.find_saved_places", AsyncMock(return_value=()))
    monkeypatch.setattr(
        "backend.ideas.worker.get_settings",
        lambda: Mock(
            geolm_enabled=True,
            ideas_public_nominatim_enabled=True,
            nominatim_public_user_agent="UAT",
        ),
    )
    monkeypatch.setattr(
        "backend.ideas.worker.PublicNominatimGeocoder",
        lambda: Mock(find_candidates=AsyncMock(side_effect=GeocoderUnavailable("offline"))),
    )

    from backend.ideas.worker import RetryStage

    with pytest.raises(RetryStage, match="place resolution unavailable"):
        await _resolve_idea_place(mention)
