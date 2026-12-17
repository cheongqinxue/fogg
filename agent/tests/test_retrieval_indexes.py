from __future__ import annotations

import os
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from backend.database import get_pool, init_database, shutdown_database
from backend.memory.retrieval import (
    HybridRetrieval,
    RetrievalPoint,
    RetrievalQuery,
    RetrievalScope,
    SearchHit,
    TextPoint,
)
from backend.memory.retrieval._text import payload_text, tokenize
from backend.memory.retrieval.bm25 import PostgresBM25Index
from backend.memory.retrieval.embeddings import (
    PostgresVectorIndex,
    SemanticTextIndex,
    SentenceTransformerEmbeddingModel,
)
from backend.memory.retrieval.service import fuse_rankings
from backend.migrate import migrate_database
from psycopg import AsyncConnection, sql
from psycopg.conninfo import make_conninfo
from pydantic import ValidationError
from utils.authorization import RequestCredentials, request_credentials
from utils.settings import AppSettings, reset_settings_for_tests


def test_retrieval_text_ignores_media_urls_and_keeps_spelling_forms() -> None:
    text = payload_text(
        {
            "title": "MTR and MTRX",
            "url": "https://example.test/MTRX",
            "image": {"url": "https://example.test/photo.jpg"},
            "caption": "Nagano station",
        }
    )

    assert text == "MTR and MTRX\nNagano station"
    assert tokenize(text) == ["mtr", "and", "mtrx", "nagano", "station"]


def testfuse_rankings_merges_sources_and_deduplicates() -> None:
    lexical = [
        SearchHit(point_id="exact", score=9.1, sources=("bm25",)),
        SearchHit(point_id="shared", score=3.2, sources=("bm25",)),
    ]
    semantic = [
        SearchHit(point_id="shared", score=0.92, metadata={"kind": "idea"}, sources=("embedding",)),
        SearchHit(point_id="related", score=0.81, sources=("embedding",)),
    ]

    hits = fuse_rankings(lexical, semantic, limit=3)

    assert [hit.point_id for hit in hits] == ["shared", "exact", "related"]
    assert hits[0].sources == ("bm25", "embedding")
    assert hits[0].metadata == {"kind": "idea"}
    assert hits[0].score == pytest.approx(1 / 62 + 1 / 61)


@pytest.mark.asyncio
async def test_hybrid_shares_prepared_text_for_indexing_and_search(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both adapters receive identical normalized input and publish on one connection."""
    conn = MagicMock()
    pool = MagicMock()
    pool.connection.return_value.__aenter__.return_value = conn
    store = AsyncMock()
    monkeypatch.setattr("backend.memory.retrieval.service.get_pool", lambda: pool)
    monkeypatch.setattr("backend.memory.retrieval.service.upsert_document", store)
    bm25, semantic = MagicMock(), MagicMock()
    for index, source in ((bm25, "bm25"), (semantic, "embedding")):
        index.prepare_point = AsyncMock(return_value=AsyncMock())
        index.search = AsyncMock(
            return_value=[SearchHit(point_id="idea:1", score=1, sources=(source,))]
        )
    retrieval = HybridRetrieval(bm25, semantic)
    content = {"title": " Hakuba ", "text": "Skiing", "image": "ignored"}

    await retrieval.add_point(
        RetrievalPoint(point_id="idea:1", content=content, metadata={"kind": "idea"})
    )
    hits = await retrieval.search(RetrievalQuery(content=content), limit=1)

    point = TextPoint(point_id="idea:1", text="Hakuba\nSkiing", metadata={"kind": "idea"})
    store.assert_awaited_once_with(conn, point)
    conn.transaction.assert_called_once_with()
    for index in (bm25, semantic):
        index.prepare_point.assert_awaited_once_with(point)
        index.prepare_point.return_value.assert_awaited_once_with(conn)
        index.search.assert_awaited_once_with(point.text, limit=4, scope=RetrievalScope())
    assert [hit.sources for hit in hits] == [("bm25", "embedding")]


@pytest.mark.asyncio
async def test_embedding_adapter_uses_configured_model_dimensions_and_prompts() -> None:
    settings = AppSettings(
        retrieval_embedding_model="test/multimodal",
        retrieval_embedding_num_dimensions=3,
        retrieval_embedding_query_prompt="query-prompt",
        retrieval_embedding_document_prompt="document-prompt",
    )
    calls: list[dict[str, object]] = []

    class FakeModel:
        def encode(self, payloads: list[dict[str, object]], **kwargs: object) -> list[list[float]]:
            calls.append({"payload": payloads[0], **kwargs})
            return [[0.25, 0.5, 0.75]]

    adapter = SentenceTransformerEmbeddingModel(
        settings,
        model_factory=lambda name, *, device: FakeModel(),
    )
    point = RetrievalPoint(
        point_id="idea:1",
        content={"text": "Nagano", "image": "validated-local-image-key"},
    )

    document = await adapter.embed_point(point.content)
    query = await adapter.embed_query("skiing")

    assert document == [0.25, 0.5, 0.75]
    assert query == document
    assert [call["prompt_name"] for call in calls] == ["document-prompt", "query-prompt"]
    assert all(call["truncate_dim"] == 3 for call in calls)
    assert all(call["normalize_embeddings"] is True for call in calls)
    assert adapter.model_name == "test/multimodal"
    assert adapter.num_dimensions == 3


@pytest.mark.asyncio
async def test_embedding_adapter_rejects_remote_media_without_loading_model() -> None:
    loaded = False

    def model_factory(_name: str, *, device: str) -> object:
        nonlocal loaded
        loaded = True
        return object()

    adapter = SentenceTransformerEmbeddingModel(
        AppSettings(retrieval_embedding_model="test/model", retrieval_embedding_num_dimensions=3),
        model_factory=model_factory,
    )
    point = RetrievalPoint(
        point_id="idea:remote-image",
        content={"text": "A mountain", "image": "https://images.example/mountain.jpg"},
    )

    with pytest.raises(ValueError, match="network fetch is disabled"):
        await adapter.embed_point(point.content)
    assert not loaded


def test_embedding_dimension_settings_are_validated() -> None:
    with pytest.raises(ValidationError):
        AppSettings(retrieval_embedding_num_dimensions=0)


@pytest.fixture
async def isolated_retrieval_database_url() -> AsyncIterator[str]:
    url = os.environ.get("FOGG_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("FOGG_TEST_POSTGRES_URL not set")
    schema_name = f"fogg_retrieval_test_{uuid4().hex}"
    async with await AsyncConnection.connect(url, autocommit=True) as conn:
        await conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema_name)))
        try:
            yield make_conninfo(url, options=f"-csearch_path={schema_name},public")
        finally:
            await conn.execute(
                sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema_name))
            )


@pytest.mark.integration
async def test_postgres_indexes_rank_exact_terms_vectors_and_scope_by_account(
    isolated_retrieval_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGENT_DATABASE_URL", isolated_retrieval_database_url)
    monkeypatch.setenv("FOGG_ENV", "test")
    monkeypatch.setenv("RETRIEVAL_EMBEDDING_MODEL", "test/model-v1")
    monkeypatch.setenv("RETRIEVAL_EMBEDDING_NUM_DIMENSIONS", "3")
    reset_settings_for_tests()
    await migrate_database(isolated_retrieval_database_url)
    await init_database()

    account_id, other_account_id = uuid4(), uuid4()
    try:
        async with get_pool().connection() as conn:
            await conn.execute(
                "INSERT INTO users(account_id) VALUES (%s), (%s)",
                (account_id, other_account_id),
            )
        from backend.accounts import _issue_session

        async with get_pool().connection() as conn:
            session = await _issue_session(conn, account_id)
            other_session = await _issue_session(conn, other_account_id)
        request_credentials.set(RequestCredentials(f"Bearer {session.access_token}"))
        point = RetrievalPoint(
            point_id="station:mtrx",
            content={"text": "MTRX station near Nagano"},
            metadata={"kind": "rail"},
        )
        other_point = RetrievalPoint(
            point_id="station:other",
            content={"text": "MTRX station"},
        )

        class FixedEmbeddings:
            async def embed_point(self, text: str) -> list[float]:
                return [1, 0, 0]

            async def embed_query(self, text: str) -> list[float]:
                return [1, 0, 0]

        settings = AppSettings(
            retrieval_embedding_model="test/model-v1", retrieval_embedding_num_dimensions=3
        )
        bm25 = PostgresBM25Index()
        vectors = PostgresVectorIndex(settings)
        hybrid = HybridRetrieval(bm25, SemanticTextIndex(FixedEmbeddings(), vectors))
        await hybrid.add_point(point)
        request_credentials.set(RequestCredentials(f"Bearer {other_session.access_token}"))
        await hybrid.add_point(other_point)
        request_credentials.set(RequestCredentials(f"Bearer {session.access_token}"))

        assert [hit.point_id for hit in await bm25.search("MTRX", limit=10)] == ["station:mtrx"]
        assert await bm25.search("MTR", limit=10) == []

        assert (await vectors.search([1, 0, 0]))[0].metadata == {"kind": "rail"}

        changed_config = PostgresVectorIndex(
            AppSettings(
                retrieval_embedding_model="test/model-v2", retrieval_embedding_num_dimensions=2
            )
        )
        async with get_pool().connection() as conn, conn.transaction():
            await changed_config.write(conn, point.point_id, [0, 1])
        assert await changed_config.search([0, 1])
        assert await vectors.search([1, 0, 0])

        hybrid_point = RetrievalPoint(
            point_id="hybrid:point",
            content={"text": "MTRX airport route"},
        )
        await hybrid.add_point(hybrid_point)
        hybrid_hits = await hybrid.search(RetrievalQuery(content={"text": "MTRX"}), limit=3)
        hybrid_hit = next(hit for hit in hybrid_hits if hit.point_id == "hybrid:point")
        assert hybrid_hit.sources == ("bm25", "embedding")

        assert await hybrid.remove_point(hybrid_point.point_id)
        assert await hybrid.remove_point(point.point_id)
        assert await vectors.search([1, 0, 0]) == []
        assert await changed_config.search([0, 1]) == []
    finally:
        request_credentials.set(None)
        await shutdown_database()


@pytest.mark.integration
async def test_geo_search_expands_places_to_account_owned_message_hits(
    isolated_retrieval_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Contained places lead to linked message hits within the current account."""
    from backend.accounts import _issue_session
    from backend.memory.retrieval import message_point_id
    from backend.memory.retrieval.geo import GeoQuery, Nearby, PostgresGeoIndex
    from backend.messages import append_message, delete_user_messages
    from backend.places import MultiPolygon, PlaceCandidate, Point, Polygon, save_place
    from langchain_core.messages import HumanMessage
    from psycopg.errors import ForeignKeyViolation

    monkeypatch.setenv("AGENT_DATABASE_URL", isolated_retrieval_database_url)
    monkeypatch.setenv("FOGG_ENV", "test")
    reset_settings_for_tests()
    await init_database()
    token = request_credentials.set(None)
    try:
        first, second = uuid4(), uuid4()
        async with get_pool().connection() as conn:
            await conn.execute("INSERT INTO users(account_id) VALUES (%s), (%s)", (first, second))
            first_session = await _issue_session(conn, first)
            second_session = await _issue_session(conn, second)

        index = PostgresGeoIndex()
        point = Point(coordinates=(137.86, 36.70))
        candidate = PlaceCandidate(
            name="Hakuba",
            country_code="JP",
            provider="fixture",
            provider_place_id="hakuba",
            point=point,
        )
        area = Polygon(
            coordinates=(
                ((137.7, 36.5), (138.0, 36.5), (138.0, 36.9), (137.7, 36.9), (137.7, 36.5)),
            )
        )
        request_credentials.set(RequestCredentials(f"Bearer {first_session.access_token}"))
        first_place = await save_place(candidate)
        assert await save_place(candidate) == first_place
        assert first_place.point_geometry == point
        await append_message(HumanMessage(id="first", content="Let's ski in Hakuba"))
        await index.replace_message_places("first", [first_place.place_id])

        request_credentials.set(RequestCredentials(f"Bearer {second_session.access_token}"))
        second_place = await save_place(candidate.model_copy(update={"boundary": area}))
        assert second_place.account_id == second
        assert second_place.boundary_geometry == MultiPolygon(coordinates=(area.coordinates,))
        await append_message(HumanMessage(id="second", content="Hakuba in spring"))
        await index.replace_message_places("second", [second_place.place_id])
        with pytest.raises(ForeignKeyViolation):
            await index.replace_message_places("second", [first_place.place_id])

        assert [hit.point_id for hit in await index.search(GeoQuery(area=area), limit=10)] == [
            message_point_id("second")
        ]
        nearby = Nearby(point=point, radius_meters=100)
        assert len(await index.search(GeoQuery(nearby=nearby), limit=10)) == 1
        assert await index.search(GeoQuery(place_id=first_place.place_id), limit=10) == []

        await delete_user_messages()
        assert await index.search(GeoQuery(area=area), limit=10) == []
    finally:
        request_credentials.reset(token)
        await shutdown_database()
        reset_settings_for_tests()
