"""Exercise durable message indexing without external model or geocoder calls."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from backend.database import get_pool
from backend.memory import recall
from backend.memory.retrieval.embeddings import OllamaEmbeddingModel
from backend.messages import MessageIndexing, append_messages, delete_user_messages
from backend.pipeline.replay import replay_dead_letter
from backend.places import PlaceCandidate, PlaceMention
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage, add_notification_metadata
from utils.settings import get_settings

pytestmark = pytest.mark.integration


async def test_message_recall_pipeline(isolated_storage_account, monkeypatch):
    from backend.messages import enrichment, indexing

    mention = PlaceMention(name="Hakuba", country_code="JP")
    extract = AsyncMock(return_value=[mention])
    monkeypatch.setattr(indexing, "extract_places", extract)
    provider = AsyncMock(
        return_value=[
            PlaceCandidate(
                name="Hakuba",
                country_code="JP",
                provider="test",
                provider_place_id="hakuba",
            )
        ]
    )

    class Provider:
        find_candidates = provider

    from backend.places import resolve_place

    async def resolve(mention, **kwargs):
        kwargs["providers"] = [Provider()]
        return await resolve_place(mention, **kwargs)

    monkeypatch.setattr(enrichment, "resolve_place", resolve)

    vec = [1.0] + [0.0] * (get_settings().retrieval_embedding_num_dimensions - 1)
    monkeypatch.setattr(OllamaEmbeddingModel, "embed_point", AsyncMock(return_value=vec))
    monkeypatch.setattr(OllamaEmbeddingModel, "embed_query", AsyncMock(return_value=vec))

    message = HumanMessage("I skied in Hakuba.", id="first")
    await append_messages(
        [
            message,
            AIMessage("", tool_calls=[{"name": "tool", "args": {}, "id": "call"}]),
            ToolMessage("Private tool output", tool_call_id="call"),
            add_notification_metadata(HumanMessage("Idea created"), source="event"),
        ]
    )
    await append_messages([message])
    extract.assert_not_awaited()
    worker = MessageIndexing()
    assert await worker.process_one()
    assert await worker.process_one()
    assert await worker.process_one()
    assert not await worker.process_one()

    second = AIMessage("Hakuba is a ski destination.", id="second")
    await append_messages([second])
    for _ in range(3):
        assert await worker.process_one()
    assert not await worker.process_one()
    assert provider.await_count == 1
    async with get_pool().connection() as conn:
        for table in ("message_places", "retrieval_vectors", "retrieval_documents"):
            cursor = await conn.execute(f"SELECT count(*) AS n FROM {table}")
            assert (await cursor.fetchone())["n"] == 2
        cursor = await conn.execute(
            "SELECT count(*) AS n FROM retrieval_terms WHERE term = 'hakuba'"
        )
        assert (await cursor.fetchone())["n"] == 2

    result = await recall({"messages": [HumanMessage("Hakuba", id="second")]})
    assert [snippet.hit.user for snippet in result.memory.messages] == ["I skied in Hakuba."]
    await delete_user_messages()
    assert await recall({"messages": [HumanMessage("Hakuba")]}) is None


async def test_exhausted_job_keeps_source_and_records_dead_letter(
    isolated_storage_account, monkeypatch
):
    from backend.messages import indexing

    monkeypatch.setattr(indexing, "extract_places", AsyncMock(side_effect=TimeoutError))
    await append_messages([HumanMessage("Hakuba", id="needs-retry")])
    worker = MessageIndexing()
    for _ in range(3):
        assert await worker.process_one()
        async with get_pool().connection() as conn:
            await conn.execute("UPDATE pgmq.q_memory_indexing SET vt = now()")
    assert not await worker.process_one()
    async with get_pool().connection() as conn:
        cursor = await conn.execute("SELECT stage, attempts, error_type FROM pipeline_dead_letters")
        assert await cursor.fetchone() == {
            "stage": "extract_places",
            "attempts": 3,
            "error_type": "TimeoutError",
        }
        cursor = await conn.execute("SELECT document_id FROM pipeline_dead_letters")
        document_id = (await cursor.fetchone())["document_id"]
        cursor = await conn.execute("SELECT message_id FROM agent_chat_messages")
        assert (await cursor.fetchone())["message_id"] == "needs-retry"

    assert sorted(
        await asyncio.gather(
            replay_dead_letter(document_id, 1),
            replay_dead_letter(document_id, 1),
        )
    ) == [False, True]
    monkeypatch.setattr(indexing, "extract_places", AsyncMock(return_value=[]))
    assert await worker.process_one()
    assert await worker.process_one()
    async with get_pool().connection() as conn:
        cursor = await conn.execute(
            "SELECT run_number, stage FROM pipeline_documents WHERE document_id = %s",
            (document_id,),
        )
        assert await cursor.fetchone() == {"run_number": 2, "stage": "publish_index"}


async def test_superseded_extraction_cannot_publish(isolated_storage_account, monkeypatch):
    from backend.messages import indexing

    entered = asyncio.Event()
    release = asyncio.Event()

    async def extract(text):
        if text == "Old version":
            entered.set()
            await release.wait()
        return []

    monkeypatch.setattr(indexing, "extract_places", extract)
    await append_messages([HumanMessage("Old version", id="edited")])
    worker = MessageIndexing()
    task = asyncio.create_task(worker.process_one())
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
        await append_messages([HumanMessage("New version", id="edited")])
    finally:
        release.set()
        await task
    async with get_pool().connection() as conn:
        cursor = await conn.execute(
            "SELECT run_number, stage, stage_results FROM pipeline_documents"
        )
        assert await cursor.fetchone() == {
            "run_number": 2,
            "stage": "extract_places",
            "stage_results": {},
        }
        cursor = await conn.execute("SELECT count(*) AS n FROM pgmq.q_memory_indexing")
        assert (await cursor.fetchone())["n"] == 1
