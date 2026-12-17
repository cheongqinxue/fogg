"""Validate recall sections against archived and enriched account data."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from backend.database import get_pool
from backend.itineraries import CreateItinerary, EditItinerary, create_itinerary, edit_itinerary
from backend.memory import MemoryRecall, RecalledIdea, RecallNotificationData, recall
from backend.memory.retrieval import SearchHit
from backend.memory.retrieval.geo import PostgresGeoIndex
from backend.messages import append_messages
from backend.places import PlaceCandidate, save_place
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage, add_notification_metadata
from psycopg.types.json import Jsonb

pytestmark = pytest.mark.integration


async def _insert_idea(account_id, *, title, caption, status="ready", location=None):
    async with get_pool().connection() as conn:
        cursor = await conn.execute(
            """INSERT INTO ideas (account_id, capture_id, capture, status, enrichment_result)
               VALUES (%s, %s, %s, %s, %s) RETURNING idea_id""",
            (
                account_id,
                uuid4(),
                Jsonb({"page_title": title, "source_url": "https://example.com/travel"}),
                status,
                Jsonb({"caption": caption, "location_name": location}),
            ),
        )
        return (await cursor.fetchone())["idea_id"]


async def test_recall_groups_ranked_hits_into_turns_and_separate_sections(
    isolated_storage_account, monkeypatch
):
    account_id = isolated_storage_account
    await append_messages(
        [
            HumanMessage("Before Hakuba we stopped in Nagano.", id="before"),
            AIMessage("How about the station café?", id="before-ai"),
            HumanMessage("We skied in Hakuba.", id="center"),
            AIMessage("HIDDEN CALL", tool_calls=[{"name": "places", "args": {}, "id": "call"}]),
            ToolMessage("HIDDEN RESULT", tool_call_id="call"),
            add_notification_metadata(HumanMessage("HIDDEN NOTICE"), source="event"),
            AIMessage("Hakuba is a good ski destination.", id="center-ai"),
            HumanMessage("We went to Matsumoto afterward.", id="after"),
            AIMessage("The castle was worth visiting.", id="after-ai"),
            HumanMessage("An unrelated later turn.", id="later"),
            AIMessage("Unrelated reply.", id="later-ai"),
            HumanMessage("Tell me about skiing in Hakuba.", id="current"),
        ]
    )
    retrieval = AsyncMock()
    retrieval.search.return_value = [
        SearchHit(point_id=f"message:{id}", score=1) for id in ("current", "center-ai", "center")
    ]
    monkeypatch.setattr("backend.memory.service.create_retrieval", lambda: retrieval)

    for name in ("Nagano", "Hakuba", "Matsumoto", "Unmentioned"):
        await save_place(PlaceCandidate(name=name, country_code="JP", provider="fixture"))
    linked = await save_place(PlaceCandidate(name="Linked resort", provider="fixture"))
    first_idea = await _insert_idea(
        account_id, title="Skiing options", caption="Snow in Hakuba", location="Linked resórt"
    )
    async with get_pool().connection() as conn:
        await conn.execute(
            "INSERT INTO idea_places (account_id, idea_id, place_id) VALUES (%s, %s, %s)",
            (account_id, first_idea, linked.place_id),
        )
        await conn.execute(
            """INSERT INTO retrieval_documents (account_id, point_id, metadata)
               VALUES (%s, 'message:center-ai', %s)""",
            (
                account_id,
                Jsonb({"place_mentions": [{"name": "Bessho Onsen", "country_code": "JP"}]}),
            ),
        )
    for number in range(3):
        await _insert_idea(account_id, title=f"Skiing list {number}", caption="More options")
    await _insert_idea(account_id, title="Skiing rejected", caption="Hidden", status="fail_check")

    result = await recall(
        {"messages": [HumanMessage("Tell me about skiing in Hakuba.", id="current")]}
    )

    assert len(result.memory.messages) == 1
    snippet = result.memory.messages[0]
    assert snippet.before.user == "Before Hakuba we stopped in Nagano."
    assert snippet.hit.user == "We skied in Hakuba."
    assert snippet.hit.assistant == "Hakuba is a good ski destination."
    assert snippet.after.assistant == "The castle was worth visiting."
    assert len(result.memory.ideas) == 3
    assert all("rejected" not in idea.title for idea in result.memory.ideas)
    assert {p.name for p in result.memory.places} == {
        "Hakuba",
        "Nagano",
        "Matsumoto",
        "Linked resort",
        "Bessho Onsen",
    }
    assert result.memory.trips is None and result.memory.itineraries == ()
    rendered = result.memory.to_agent_text()
    for title in ("Message snippets", "Ideas", "Places", "Trips", "Itineraries"):
        assert f"## {title}" in rendered
    assert "HIDDEN" not in rendered
    assert "Unrelated" not in rendered
    previous = add_notification_metadata(
        HumanMessage(rendered),
        source="memory_recall",
        data=RecallNotificationData(recall=result.memory).model_dump(mode="json"),
    )
    follow_up = await recall(
        {"messages": [previous, HumanMessage("Tell me about skiing in Hakuba.", id="current")]}
    )
    assert follow_up is not None and follow_up.memory is not None
    assert follow_up.memory.messages == ()
    assert follow_up.memory.places == ()
    assert len(follow_up.memory.ideas) == 1
    assert follow_up.memory.ideas[0] not in result.memory.ideas


async def test_ideas_recall_is_available_without_indexed_chat(isolated_storage_account):
    idea_id = await _insert_idea(
        isolated_storage_account,
        title="Skiing in Hakuba",
        caption="Snow and gondolas",
        location="Hakuba",
    )
    result = await recall({"messages": [HumanMessage("Where can I ski?")]})
    assert result.memory.messages == ()
    assert [idea.idea_id for idea in result.memory.ideas] == [idea_id]
    assert [(place.name, place.place_id) for place in result.memory.places] == [("Hakuba", None)]
    assert await recall({"messages": [HumanMessage("Aquarium")]}) is None


async def test_itinerary_recall_is_account_scoped_and_tracks_versions(
    isolated_storage_account, authenticated_storage_session, monkeypatch
):
    monkeypatch.setattr("backend.memory.service.recognize_toponyms", AsyncMock(return_value=()))
    draft = CreateItinerary(
        action="create",
        trip_name="Winter holiday",
        name="Rail option",
        steps=[
            {"kind": "home", "label": "Depart home"},
            {"kind": "activity", "label": "Ski in Hakuba"},
            {"kind": "home", "label": "Return home"},
        ],
    )
    first = await create_itinerary(draft)
    async with get_pool().connection() as conn:
        cursor = await conn.execute("INSERT INTO users DEFAULT VALUES RETURNING account_id")
        other = await cursor.fetchone()
    await authenticated_storage_session(other["account_id"])
    await create_itinerary(draft)
    await authenticated_storage_session(isolated_storage_account)

    latest = HumanMessage("Can we plan a trip to Hakuba?")
    update = await recall({"messages": [latest]})
    (itinerary,) = update.memory.itineraries
    assert itinerary.itinerary_version_id == first.itinerary_version_id
    rendered = update.memory.to_agent_text()
    assert "Winter holiday: Rail option" in rendered
    assert "2. activity: Ski in Hakuba" in rendered
    assert str(first.itinerary_version_id) in rendered

    data = RecallNotificationData(recall=update.memory)
    previous = add_notification_metadata(
        HumanMessage(rendered), source="memory_recall", data=data.model_dump(mode="json")
    )
    state = {"messages": [previous, latest]}
    assert await recall(state) is None

    second = await edit_itinerary(
        EditItinerary(
            action="edit", itinerary_version_id=first.itinerary_version_id, name="New plan"
        )
    )
    update = await recall(state)
    assert [item.itinerary_version_id for item in update.memory.itineraries] == [
        second.itinerary_version_id
    ]
    assert await recall({"messages": [HumanMessage("Aquarium")]}) is None


async def test_recall_uses_newly_published_links_and_skips_previously_recalled_items(
    isolated_storage_account, monkeypatch
):
    account_id = isolated_storage_account
    earlier = HumanMessage("The other trip was a good one.", id="archived")
    source = HumanMessage("Let's go there.", id="source")
    latest = HumanMessage("What else could we do there?", id="latest")
    await append_messages([earlier, source, latest])
    place = await save_place(PlaceCandidate(name="Hakuba", provider="fixture"))
    known = [
        await _insert_idea(account_id, title=f"Already recalled {index}", caption="Skiing")
        for index in range(3)
    ]
    fresh = await _insert_idea(account_id, title="Snowshoeing", caption="A winter trail")
    previous = add_notification_metadata(
        HumanMessage("Previously recalled ideas"),
        source="memory_recall",
        data=RecallNotificationData(
            recall=MemoryRecall(
                ideas=[RecalledIdea(idea_id=id, source_url="https://example.test") for id in known]
            )
        ).model_dump(mode="json"),
    )
    state = {"messages": [source, previous, latest]}
    retrieval = AsyncMock()
    retrieval.search.return_value = []
    monkeypatch.setattr("backend.memory.service.create_retrieval", lambda: retrieval)
    monkeypatch.setattr("backend.memory.service.recognize_toponyms", AsyncMock(return_value=()))
    async with get_pool().connection() as conn:
        await conn.execute(
            "INSERT INTO retrieval_documents (account_id, point_id) VALUES (%s, 'message:archived')",
            (account_id,),
        )
        async with conn.cursor() as cursor:
            await cursor.executemany(
                "INSERT INTO idea_places (account_id, idea_id, place_id) VALUES (%s, %s, %s)",
                [(account_id, idea_id, place.place_id) for idea_id in (*known, fresh)],
            )

    assert await recall(state) is None
    await PostgresGeoIndex().replace_message_places(earlier.id, [place.place_id])
    await PostgresGeoIndex().replace_message_places(source.id, [place.place_id])

    update = await recall(state)

    assert update is not None and update.memory is not None
    assert update.checked_place_links == ((source.id, str(place.place_id)),)
    assert [idea.idea_id for idea in update.memory.ideas] == [fresh]
    assert [snippet.hit.user_message_id for snippet in update.memory.messages] == [earlier.id]
    assert update.memory.messages[0].after is None
    assert (
        await recall(
            {
                **state,
                "checked_recall_place_links": [list(link) for link in update.checked_place_links],
            }
        )
        is None
    )
