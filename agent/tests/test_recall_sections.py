"""Validate recall sections against archived and enriched account data."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from backend.database import get_pool
from backend.memory import recall
from backend.memory.retrieval import SearchHit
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
        account_id, title="Skiing options", caption="Snow in Hakuba", location="Nozawa"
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

    assert len(result.messages) == 1
    snippet = result.messages[0]
    assert snippet.before.user == "Before Hakuba we stopped in Nagano."
    assert snippet.hit.user == "We skied in Hakuba."
    assert snippet.hit.assistant == "Hakuba is a good ski destination."
    assert snippet.after.assistant == "The castle was worth visiting."
    assert len(result.ideas) == 3
    assert all("rejected" not in idea.title for idea in result.ideas)
    assert {p.name for p in result.places} == {
        "Hakuba",
        "Nagano",
        "Matsumoto",
        "Nozawa",
        "Linked resort",
        "Bessho Onsen",
    }
    assert result.trips is None and result.itineraries is None
    rendered = result.to_agent_text()
    for title in ("Message snippets", "Ideas", "Places", "Trips", "Itineraries"):
        assert f"## {title}" in rendered
    assert "HIDDEN" not in rendered
    assert "Unrelated" not in rendered


async def test_ideas_recall_is_available_without_indexed_chat(isolated_storage_account):
    idea_id = await _insert_idea(
        isolated_storage_account, title="Skiing in Hakuba", caption="Snow and gondolas"
    )
    result = await recall({"messages": [HumanMessage("Where can I ski?")]})
    assert result.messages == ()
    assert [idea.idea_id for idea in result.ideas] == [idea_id]
    assert await recall({"messages": [HumanMessage("Aquarium")]}) is None
