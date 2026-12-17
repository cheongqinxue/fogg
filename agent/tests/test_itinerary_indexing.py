"""Exercise the itinerary worker and all three recall paths against Postgres."""

from unittest.mock import AsyncMock

import pytest
from backend.database import get_pool
from backend.itineraries import (
    CreateItinerary,
    EditItinerary,
    ItineraryIndexing,
    backfill_itinerary_indexing,
    create_itinerary,
    edit_itinerary,
)
from backend.memory import recall
from backend.memory.retrieval import HybridRetrieval, RetrievalScope, itinerary_point_id
from backend.memory.retrieval.bm25 import PostgresBM25Index
from backend.memory.retrieval.embeddings import PostgresVectorIndex, SemanticTextIndex
from backend.memory.retrieval.geo import GeoQuery, PostgresGeoIndex
from backend.memory.store import indexed_itinerary_points
from backend.places import PlaceCandidate, PlaceMention
from langchain_core.messages import HumanMessage
from utils.settings import AppSettings


def _steps(activity):
    return [
        {"kind": "home", "label": "Depart home"},
        {"kind": "activity", "label": activity},
        {"kind": "home", "label": "Return home"},
    ]


@pytest.mark.integration
async def test_backfill_queues_an_existing_selected_version_once(isolated_storage_account):
    async with get_pool().connection() as conn:
        cursor = await conn.execute(
            "INSERT INTO trips (account_id, name) VALUES (%s, 'Saved trip') RETURNING trip_id",
            (isolated_storage_account,),
        )
        trip_id = (await cursor.fetchone())["trip_id"]
        cursor = await conn.execute(
            """INSERT INTO itinerary_versions (trip_id, version_number) VALUES (%s, 1)
               RETURNING itinerary_version_id""",
            (trip_id,),
        )
        version_id = (await cursor.fetchone())["itinerary_version_id"]
        await conn.execute(
            "UPDATE trips SET head_itinerary_version_id = %s WHERE trip_id = %s",
            (version_id, trip_id),
        )
    await backfill_itinerary_indexing()
    await backfill_itinerary_indexing()
    async with get_pool().connection() as conn:
        cursor = await conn.execute(
            """SELECT d.itinerary_version_id, q.message->>'stage' AS stage
               FROM pgmq.q_itinerary_indexing q
               JOIN pipeline_documents d ON d.document_id::text = q.message->>'document_id'"""
        )
        assert await cursor.fetchall() == [
            {"itinerary_version_id": version_id, "stage": "extract_places"}
        ]


@pytest.mark.integration
async def test_itinerary_revision_filters_older_matches_before_ranking(
    isolated_storage_account, monkeypatch
):
    async def extract(text):
        if "Otaru" in text:
            return [PlaceMention(name="Otaru", country_code="JP")]
        return [PlaceMention(name="Verbier", country_code="CH")]

    async def resolve(mentions):
        return [
            PlaceCandidate(name=m.name, country_code=m.country_code, provider="fixture")
            for m in mentions
        ]

    async def embed(text):
        if "ski" in text.casefold():
            return [1, 0, 0]
        if "Otaru" in text or "soak" in text:
            return [0, 1, 0]
        return [0, 0, 1]

    embeddings = AsyncMock()
    embeddings.embed_query.side_effect = embed
    embeddings.embed_point.side_effect = embed
    vectors = PostgresVectorIndex(
        AppSettings(
            retrieval_embedding_model="itinerary/fixture", retrieval_embedding_num_dimensions=3
        )
    )
    bm25 = PostgresBM25Index()
    retrieval = HybridRetrieval(bm25, SemanticTextIndex(embeddings, vectors))
    monkeypatch.setattr("backend.itineraries.indexing.create_retrieval", lambda: retrieval)
    monkeypatch.setattr("backend.itineraries.indexing.extract_places", extract)
    monkeypatch.setattr("backend.itineraries.indexing.resolve_mentions", resolve)
    monkeypatch.setattr("backend.memory.service.create_retrieval", lambda: retrieval)
    monkeypatch.setattr("backend.memory.service.recognize_toponyms", AsyncMock(return_value=()))

    worker = ItineraryIndexing()
    original = await create_itinerary(
        CreateItinerary(
            action="create",
            trip_name="Winter break",
            name="First draft",
            steps=_steps("Ski in Verbier"),
        )
    )
    for _ in range(3):
        assert await worker.process_one()
    assert not await worker.process_one()
    revision = await edit_itinerary(
        EditItinerary(
            action="edit",
            itinerary_version_id=original.itinerary_version_id,
            name="Second draft",
            steps=_steps("Private onsen in Otaru"),
        )
    )
    # The current version is visible through the SQL fallback before any worker runs.
    pending = await recall({"messages": [HumanMessage("Otaru")]})
    assert [i.itinerary_version_id for i in pending.memory.itineraries] == [
        revision.itinerary_version_id
    ]
    for _ in range(3):
        assert await worker.process_one()
    assert not await worker.process_one()

    first_id = itinerary_point_id(original.itinerary_version_id)
    second_id = itinerary_point_id(revision.itinerary_version_id)
    async with get_pool().connection() as conn:
        scope = RetrievalScope(point_ids=await indexed_itinerary_points(conn, set()))
        cursor = await conn.execute(
            "SELECT point_id, search_text FROM retrieval_documents WHERE account_id = %s",
            (isolated_storage_account,),
        )
        docs = {row["point_id"]: row["search_text"] for row in await cursor.fetchall()}
    assert set(docs) == {first_id, second_id}
    assert docs[second_id] == "Winter break\nSecond draft\nPrivate onsen in Otaru"
    assert embeddings.embed_point.await_args.args == (docs[second_id],)
    assert scope.point_ids == (second_id,)
    assert [hit.point_id for hit in await vectors.search([1, 0, 0], limit=1)] == [first_id]
    assert [hit.point_id for hit in await vectors.search([1, 0, 0], limit=1, scope=scope)] == [
        second_id
    ]
    assert await bm25.search("Verbier", limit=1, scope=scope) == []
    assert [hit.point_id for hit in await bm25.search("Otaru", limit=1, scope=scope)] == [second_id]
    geo = PostgresGeoIndex()
    assert await geo.search_itineraries(GeoQuery(country_code="CH"), limit=1) == []
    assert [
        hit.point_id for hit in await geo.search_itineraries(GeoQuery(country_code="JP"), limit=1)
    ] == [second_id]

    for query in ("Otaru", "Somewhere to soak", "Japan"):
        result = await recall({"messages": [HumanMessage(query)]})
        assert [i.itinerary_version_id for i in result.memory.itineraries] == [
            revision.itinerary_version_id
        ]
    assert await recall({"messages": [HumanMessage("ski trip in Verbier")]}) is None

    skipped = await edit_itinerary(
        EditItinerary(
            action="edit", itinerary_version_id=revision.itinerary_version_id, name="Skipped"
        )
    )
    await edit_itinerary(
        EditItinerary(
            action="edit", itinerary_version_id=skipped.itinerary_version_id, name="Final"
        )
    )
    assert await worker.process_one()
    async with get_pool().connection() as conn:
        cursor = await conn.execute(
            "SELECT stage FROM pipeline_documents WHERE itinerary_version_id = %s",
            (skipped.itinerary_version_id,),
        )
        assert await cursor.fetchone() == {"stage": "cancelled"}
