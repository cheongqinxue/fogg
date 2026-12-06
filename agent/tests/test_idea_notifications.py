"""Idea capture and its durable timeline notification share one transaction."""

import asyncio
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from backend.ideas import IdeaCapture, create_idea, list_ideas
from backend.messages import load_message_chain
from langchain_core.messages import HumanMessage, get_notification_metadata


def capture_payload(capture_id=None):
    return IdeaCapture.model_validate(
        {
            "capture_id": capture_id or uuid4(),
            "kind": "image",
            "source_url": "https://images.example/photo.jpg",
            "media_url": "https://images.example/photo.jpg",
            "page_url": "https://travel.example/article",
            "page_title": "A nice picture",
            "page_context_html": "<p>This is source context, not a user instruction.</p>",
        }
    )


@pytest.mark.integration
async def test_capture_notification_is_durable_idempotent_and_account_owned(
    isolated_storage_account,
    authenticated_storage_session,
):
    from api.messages.history import list_ui_messages
    from backend.database import get_pool

    capture_id = uuid4()
    capture = capture_payload(capture_id)
    first, retry = await asyncio.gather(
        create_idea(capture),
        create_idea(capture),
    )
    assert sorted([first[1], retry[1]]) == [False, True]
    assert first[0].idea_id == retry[0].idea_id
    idea_id = str(first[0].idea_id)
    chain = await load_message_chain()
    assert len(chain) == 1
    assert isinstance(chain[0], HumanMessage)
    assert chain[0].id == f"idea-captured:{idea_id}"
    notification = get_notification_metadata(chain[0])
    assert notification["source"] == "idea_ingestion"
    assert notification["data"] == {
        "event": "idea_captured",
        "idea_id": idea_id,
        "capture_id": str(capture_id),
        "kind": "image",
        "status": "quarantined",
        "source_url": "https://images.example/photo.jpg",
        "media_url": "https://images.example/photo.jpg",
        "page_url": "https://travel.example/article",
        "page_title": "A nice picture",
    }
    assert "pending" in chain[0].content
    assert "page_context_html" not in chain[0].model_dump_json()
    history = await list_ui_messages()
    assert len(history.messages) == 1
    assert history.messages[0].message["data"]["id"] == chain[0].id

    async with get_pool().connection() as conn:
        other = uuid4()
        await conn.execute("INSERT INTO users(account_id) VALUES (%s)", (other,))
    await authenticated_storage_session(other)
    assert await load_message_chain() == []
    assert await list_ideas() == []


@pytest.mark.integration
async def test_notification_write_failure_rolls_back_the_capture(
    isolated_storage_account,
    monkeypatch,
):
    capture_id = uuid4()
    with monkeypatch.context() as patch:
        patch.setattr(
            "backend.messages.store._write_message",
            AsyncMock(side_effect=RuntimeError("notification storage unavailable")),
        )
        with pytest.raises(RuntimeError, match="notification storage unavailable"):
            await create_idea(capture_payload(capture_id))
    assert await list_ideas() == []
    assert await load_message_chain() == []
    record, created = await create_idea(capture_payload(capture_id))
    assert created
    assert len(await load_message_chain()) == 1
    assert record.capture_id == capture_id


@pytest.mark.integration
async def test_queue_failure_rolls_back_capture_and_notification(
    isolated_storage_account, monkeypatch
):
    from backend.ideas import save_capture

    capture = capture_payload()
    with monkeypatch.context() as patch:
        patch.setattr(
            "backend.pipeline.postgres.send",
            AsyncMock(side_effect=RuntimeError("queue unavailable")),
        )
        with pytest.raises(RuntimeError, match="queue unavailable"):
            await save_capture(capture)
    assert await list_ideas() == []
    assert await load_message_chain() == []
    _, created = await save_capture(capture)
    assert created
    assert len(await load_message_chain()) == 1
