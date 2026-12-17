"""Verify foreground GeoLM recall and independent background LLM recording."""

import asyncio
import re
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from backend.etl import RetryStage
from backend.ideas import worker as ideas
from backend.memory import RecalledIdea
from backend.memory import service as memory
from backend.messages import enrichment, indexing
from backend.messages._models import ExtractedPlaces
from backend.pipeline import PipelineDocument
from backend.places import (
    GeocoderUnavailable,
    LocalNominatimGeocoder,
    Place,
    PlaceCandidate,
    PlaceLinkContext,
    PlaceMention,
    PlaceResolution,
    Polygon,
)
from backend.places.geolm import RecognizedToponym
from langchain_core.messages import (
    AIMessage,
    HumanMessage,
    ToolMessage,
    add_notification_metadata,
    message_to_dict,
)


def _mock_pool(row: dict | None) -> MagicMock:
    pool = MagicMock()
    conn = pool.connection.return_value.__aenter__.return_value
    conn.execute = AsyncMock()
    conn.execute.return_value.fetchone = AsyncMock(return_value=row)
    return pool


async def test_message_extraction_uses_llm_when_geolm_is_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEOLM_ENABLED", "true")
    text = "I skied in Hakuba."
    mention = PlaceMention(name="Hakuba", country_code="JP", parent_region="Nagano")
    invoke = AsyncMock(return_value=ExtractedPlaces(places=[mention]))
    model = MagicMock()
    model.with_structured_output.return_value.ainvoke = invoke
    monkeypatch.setattr(enrichment, "create_chat_model", lambda **_: model)

    assert await enrichment.extract_places(text) == [mention]
    model.with_structured_output.assert_called_once_with(ExtractedPlaces, method="json_schema")
    assert invoke.await_args.args[0][-1] == ("human", text)


async def test_message_recording_uses_configured_local_nominatim(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An enabled private geocoder supplies candidates for background messages."""
    monkeypatch.setenv("GEOLM_ENABLED", "true")
    monkeypatch.setenv("MESSAGES_PRIVATE_NOMINATIM_ENABLED", "true")
    monkeypatch.setenv("NOMINATIM_LOCAL_BASE_URL", "http://nominatim.internal")
    mention = PlaceMention(name="Hakuba")
    candidate = PlaceCandidate(name="Hakuba", country_code="JP", provider="nominatim_local")
    resolve = AsyncMock(return_value=PlaceResolution(candidates=(candidate,)))
    monkeypatch.setattr(enrichment, "resolve_place", resolve)

    assert await enrichment.resolve_mentions([mention]) == [candidate]

    resolve.assert_awaited_once()
    (provider,) = resolve.await_args.kwargs["providers"]
    assert isinstance(provider, LocalNominatimGeocoder)


async def test_message_indexing_keeps_qualified_resolution_when_geolm_is_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Background resolution uses the LLM qualifiers and leaves the GeoLM linker idle."""
    monkeypatch.setenv("GEOLM_ENABLED", "true")
    text = "On the Texas road trip, can we stop in Paris?"
    mention = PlaceMention(name="Paris")
    candidate = PlaceCandidate(
        name="Paris", country_code="US", parent_region="Texas", provider="fixture"
    )
    document = PipelineDocument(
        document_id=uuid4(),
        account_id=uuid4(),
        message_id="message-1",
        idea_id=None,
        run_number=1,
        stage="resolve_places",
        stage_results={"extract_places": {"mentions": [mention.model_dump(mode="json")]}},
    )
    pool = _mock_pool(
        {
            "id": 1,
            "account_id": document.account_id,
            "message_id": document.message_id,
            "message": message_to_dict(HumanMessage(text)),
            "created_at": "2026-12-10T00:00:00Z",
        }
    )
    monkeypatch.setattr(indexing, "get_pool", lambda: pool)
    resolve = AsyncMock(return_value=PlaceResolution(candidates=(candidate,)))
    monkeypatch.setattr(enrichment, "resolve_place", resolve)

    stage, payload, _ = await indexing.MessageIndexing().prepare(document)

    assert stage == "publish_index"
    assert payload["places"] == [candidate.model_dump(mode="json")]
    assert resolve.await_args.args[0] == mention
    assert resolve.await_args.kwargs["require_country_match"] is True
    assert resolve.await_args.kwargs.get("context") is None
    assert not resolve.await_args.kwargs.get("allow_public_nominatim")


async def test_idea_place_resolution_can_abstain_without_losing_caption(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unresolved place leaves the idea available for publication."""
    monkeypatch.setenv("GEOLM_ENABLED", "true")
    text = "Parc de la Tête d’Or is in Lyon, France."
    caption = "A walk around the park"
    document = PipelineDocument(
        document_id=uuid4(),
        account_id=uuid4(),
        message_id=None,
        idea_id=uuid4(),
        run_number=1,
        stage="resolve_place",
        stage_results={
            "enrich_capture": {
                "enrichment": {
                    "caption": caption,
                    "location_name": "Parc de la Tête d’Or",
                    "location_country_code": "FR",
                }
            }
        },
    )
    capture_id = uuid4()
    pool = _mock_pool(
        {
            "idea_id": document.idea_id,
            "account_id": document.account_id,
            "capture_id": capture_id,
            "capture": {
                "capture_id": capture_id,
                "kind": "page",
                "source_url": "https://example.test/park",
            },
            "status": "enriching",
            "source_context": text,
            "created_at": "2026-12-10T00:00:00Z",
            "updated_at": "2026-12-10T00:00:00Z",
        }
    )
    monkeypatch.setattr(ideas, "get_pool", lambda: pool)
    resolve = AsyncMock(return_value=PlaceResolution())
    monkeypatch.setattr(ideas, "_resolve_idea_place", resolve)

    stage, payload, _ = await ideas.IdeasWorker().prepare(document)

    assert stage == "publish_idea"
    assert payload["place"] is None
    assert payload["enrichment"]["caption"] == caption
    assert payload["enrichment"]["location_resolution"] == "not_found"
    resolve.assert_awaited_once()
    assert resolve.await_args.args[0].country_code == "FR"
    assert resolve.await_args.kwargs == {}


async def test_idea_recording_retries_geocoder_outages_when_geolm_is_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A provider outage should retry the stage instead of failing the idea."""
    monkeypatch.setenv("GEOLM_ENABLED", "true")
    monkeypatch.setenv("IDEAS_PUBLIC_NOMINATIM_ENABLED", "true")
    monkeypatch.setenv("NOMINATIM_PUBLIC_USER_AGENT", "Offline unit test")
    monkeypatch.setattr(ideas, "find_saved_places", AsyncMock(return_value=()))
    resolve = AsyncMock(side_effect=GeocoderUnavailable("temporarily unavailable"))
    monkeypatch.setattr(ideas.PublicNominatimGeocoder, "find_candidates", resolve)
    mention = PlaceMention(name="Hakuba", country_code="JP")

    with pytest.raises(RetryStage):
        await ideas._resolve_idea_place(mention)

    resolve.assert_awaited_once()


@pytest.mark.parametrize("country_query", [True, False])
async def test_recall_retrieves_ideas_through_resolved_geography(
    monkeypatch: pytest.MonkeyPatch, country_query: bool
) -> None:
    """Recall follows country and area links even without any archived message hits."""
    monkeypatch.setenv("GEOLM_ENABLED", "true")
    monkeypatch.setenv("MEMORY_PUBLIC_NOMINATIM_ENABLED", "false" if country_query else "true")
    monkeypatch.setenv("NOMINATIM_PUBLIC_USER_AGENT", "Offline unit test")
    place_name = "Japan" if country_query else "Hakuba"
    text = f"Hey, {place_name} is interesting."
    recognize = AsyncMock(
        return_value=()
        if country_query
        else (RecognizedToponym(name=place_name, start=5, end=5 + len(place_name)),)
    )
    monkeypatch.setattr(memory, "recognize_toponyms", recognize)
    boundary = Polygon(coordinates=(((137, 36), (138, 36), (138, 37), (137, 36)),))
    saved_place = Place(
        account_id=uuid4(),
        place_id=uuid4(),
        name="Zenkōji Temple" if country_query else "Hakuba ski area",
        provider="fixture",
        country_code="JP",
    )
    match = PlaceCandidate(name="Hakuba", country_code="JP", boundary=boundary, provider="fixture")
    resolve = AsyncMock(return_value=PlaceResolution(candidates=() if country_query else (match,)))
    monkeypatch.setattr(memory, "resolve_place", resolve)
    find_area = AsyncMock(return_value=(saved_place,))
    monkeypatch.setattr(memory, "find_saved_places_in_area", find_area)
    pool = _mock_pool(None)
    conn = pool.connection.return_value.__aenter__.return_value
    conn.execute.return_value.fetchall = AsyncMock(return_value=[])
    monkeypatch.setattr(memory, "get_pool", lambda: pool)
    monkeypatch.setattr(
        memory, "authorized_account_id", AsyncMock(return_value=saved_place.account_id)
    )
    idea = RecalledIdea(
        idea_id=uuid4(), title=saved_place.name, source_url="https://example.test/idea"
    )
    read_ideas = AsyncMock(return_value=([idea], []))
    monkeypatch.setattr(memory, "read_ideas", read_ideas)
    monkeypatch.setattr(memory, "read_places", AsyncMock(return_value=[]))
    monkeypatch.setattr(memory, "read_snippets", AsyncMock(return_value=([], set(), [])))
    monkeypatch.setattr(memory, "read_itineraries", AsyncMock(return_value=[]))
    monkeypatch.setattr(memory, "indexed_itinerary_points", AsyncMock(return_value=()))

    history = (
        []
        if country_query
        else [
            HumanMessage("I'm planning a trip."),
            HumanMessage("I want to ski."),
            AIMessage("Consider the Japanese Alps."),
            AIMessage("", tool_calls=[{"name": "tool", "args": {}, "id": "tool-1"}]),
            ToolMessage("Hidden tool result", tool_call_id="tool-1"),
            add_notification_metadata(HumanMessage("An idea is ready"), source="idea_ingestion"),
        ]
    )
    result = await memory.recall({"messages": [*history, HumanMessage(text)]})
    recognize.assert_awaited_once_with(text)

    assert result is not None
    assert result.memory.ideas == (idea,)
    if country_query:
        read_ideas.assert_awaited_once_with(conn, text, [], ["JP"], set())
        find_area.assert_not_awaited()
        resolve.assert_not_awaited()
    else:
        read_ideas.assert_awaited_once_with(conn, text, [saved_place.place_id], [], set())
        find_area.assert_awaited_once()
        assert find_area.await_args.kwargs.get("area") == boundary
        assert find_area.await_args.kwargs.get("country_code") is None
        resolve.assert_awaited_once()
        (provider,) = resolve.await_args.kwargs["providers"]
        assert isinstance(provider, memory.PublicNominatimGeocoder)
        assert resolve.await_args.kwargs["context"] == PlaceLinkContext(
            current=text, previous=("Consider the Japanese Alps.", "I want to ski.")
        )


@pytest.mark.parametrize("times_out", ["resolution", "polygon"])
async def test_recall_continues_with_text_when_geography_times_out(
    monkeypatch: pytest.MonkeyPatch, times_out: str
) -> None:
    """A slow geographic lookup must not suppress lexical idea recall."""
    monkeypatch.setenv("GEOLM_ENABLED", "true")
    text = "Any skiing ideas for Hakuba?"
    monkeypatch.setattr(
        memory,
        "recognize_toponyms",
        AsyncMock(return_value=(RecognizedToponym(name="Hakuba", start=21, end=27),)),
    )
    if times_out == "resolution":
        monkeypatch.setattr(memory, "resolve_place", AsyncMock(side_effect=TimeoutError))
    else:
        boundary = Polygon(coordinates=(((137, 36), (138, 36), (138, 37), (137, 36)),))
        place = PlaceCandidate(name="Hakuba", provider="fixture", boundary=boundary)
        monkeypatch.setattr(
            memory, "resolve_place", AsyncMock(return_value=PlaceResolution(candidates=(place,)))
        )
        monkeypatch.setattr(
            memory, "find_saved_places_in_area", AsyncMock(side_effect=TimeoutError)
        )
    pool = _mock_pool(None)
    conn = pool.connection.return_value.__aenter__.return_value
    conn.execute.return_value.fetchall = AsyncMock(return_value=[])
    monkeypatch.setattr(memory, "get_pool", lambda: pool)
    monkeypatch.setattr(memory, "authorized_account_id", AsyncMock(return_value=uuid4()))
    idea = RecalledIdea(
        idea_id=uuid4(), title="Skiing in Hakuba", source_url="https://example.test/skiing"
    )
    read_ideas = AsyncMock(return_value=([idea], []))
    monkeypatch.setattr(memory, "read_ideas", read_ideas)
    monkeypatch.setattr(memory, "read_places", AsyncMock(return_value=[]))
    monkeypatch.setattr(memory, "read_snippets", AsyncMock(return_value=([], set(), [])))
    monkeypatch.setattr(memory, "read_itineraries", AsyncMock(return_value=[]))
    monkeypatch.setattr(memory, "indexed_itinerary_points", AsyncMock(return_value=()))

    result = await memory.recall({"messages": [HumanMessage(text)]})

    assert result is not None
    assert result.memory.ideas == (idea,)
    read_ideas.assert_awaited_once_with(conn, text, [], [], set())


async def test_recall_searches_all_unique_toponyms_with_bounded_concurrency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Repeated names take one slot and fast geo searches can cover more than four places."""
    names = ["Hakuba", "Nagano", "Matsumoto", "Ueda", "Nozawa"]
    text = "Hakuba HAKUBA Nagano Matsumoto Ueda Nozawa"
    toponyms = tuple(
        RecognizedToponym(name=match.group(), start=match.start(), end=match.end())
        for match in re.finditer(r"\w+", text)
    )
    monkeypatch.setattr(memory, "recognize_toponyms", AsyncMock(return_value=toponyms))
    account_id = uuid4()
    places = {
        name: Place(account_id=account_id, place_id=uuid4(), name=name, provider="fixture")
        for name in names
    }
    resolve = AsyncMock(
        side_effect=lambda mention, **_: PlaceResolution(candidates=(places[mention.name],))
    )
    monkeypatch.setattr(memory, "resolve_place", resolve)
    pool = _mock_pool({"indexed": True})
    conn = pool.connection.return_value.__aenter__.return_value
    conn.execute.return_value.fetchall = AsyncMock(return_value=[])
    monkeypatch.setattr(memory, "get_pool", lambda: pool)
    monkeypatch.setattr(memory, "authorized_account_id", AsyncMock(return_value=account_id))
    monkeypatch.setattr(memory, "read_ideas", AsyncMock(return_value=([], [])))
    monkeypatch.setattr(memory, "read_places", AsyncMock(return_value=[]))
    monkeypatch.setattr(memory, "read_snippets", AsyncMock(return_value=([], set(), [])))
    monkeypatch.setattr(memory, "read_itineraries", AsyncMock(return_value=[]))
    monkeypatch.setattr(memory, "indexed_itinerary_points", AsyncMock(return_value=()))
    monkeypatch.setattr(
        memory, "create_retrieval", lambda: MagicMock(search=AsyncMock(return_value=[]))
    )
    active_geo_searches = 0
    peak_geo_searches = 0

    async def search(query, *, limit, exclude_message_ids):
        nonlocal active_geo_searches, peak_geo_searches
        active_geo_searches += 1
        peak_geo_searches = max(peak_geo_searches, active_geo_searches)
        await asyncio.sleep(0)
        active_geo_searches -= 1
        return []

    geo_search = AsyncMock(side_effect=search)
    monkeypatch.setattr(memory, "PostgresGeoIndex", lambda: MagicMock(search=geo_search))

    assert await memory.recall({"messages": [HumanMessage(text)]}) is None
    assert [attempt.args[0].name for attempt in resolve.await_args_list] == names
    assert [attempt.args[0].place_id for attempt in geo_search.await_args_list] == [
        place.place_id for place in places.values()
    ]
    assert peak_geo_searches == 4
