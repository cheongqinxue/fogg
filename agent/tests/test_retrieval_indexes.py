from __future__ import annotations

import os
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from pydantic import ValidationError
from psycopg import AsyncConnection, sql
from psycopg.conninfo import make_conninfo

from backend.retrieval import (
    HybridRetrieval,
    RetrievalPoint,
    RetrievalQuery,
    SearchHit,
)
from backend.retrieval._text import payload_text, tokenize
from backend.retrieval.service import _reciprocal_rank_fusion
from backend.retrieval.embeddings import SentenceTransformerEmbeddingModel
from backend.retrieval.bm25 import PostgresBM25Index
from backend.retrieval.embeddings import PostgresVectorIndex
from backend.database import get_pool, init_database, shutdown_database
from backend.migrate import migrate_database
from utils.settings import AppSettings, reset_settings_for_tests
from utils.authorization import RequestCredentials, request_credentials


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


def test_reciprocal_rank_fusion_merges_sources_and_deduplicates() -> None:
    lexical = [
        SearchHit(point_id="exact", score=9.1, sources=("bm25",)),
        SearchHit(point_id="shared", score=3.2, sources=("bm25",)),
    ]
    semantic = [
        SearchHit(point_id="shared", score=0.92, metadata={"kind": "idea"}, sources=("embedding",)),
        SearchHit(point_id="related", score=0.81, sources=("embedding",)),
    ]

    hits = _reciprocal_rank_fusion(lexical, semantic, limit=3)

    assert [hit.point_id for hit in hits] == ["shared", "exact", "related"]
    assert hits[0].sources == ("bm25", "embedding")
    assert hits[0].metadata == {"kind": "idea"}
    assert hits[0].score == pytest.approx(1 / 62 + 1 / 61)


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

    document = await adapter.embed_point(point)
    query = await adapter.embed_query(RetrievalQuery(content={"text": "skiing"}))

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
        await adapter.embed_point(point)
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
        bm25 = PostgresBM25Index()
        await bm25.add_point(point)
        request_credentials.set(RequestCredentials(f"Bearer {other_session.access_token}"))
        await bm25.add_point(other_point)
        request_credentials.set(RequestCredentials(f"Bearer {session.access_token}"))

        assert [hit.point_id for hit in await bm25.search("MTRX")] == ["station:mtrx"]
        assert await bm25.search("MTR") == []

        settings = AppSettings(
            retrieval_embedding_model="test/model-v1", retrieval_embedding_num_dimensions=3
        )
        vectors = PostgresVectorIndex(settings)
        await vectors.add_point(point, [1, 0, 0])
        assert (await vectors.search([1, 0, 0]))[0].metadata == {"kind": "rail"}

        changed_config = PostgresVectorIndex(
            AppSettings(
                retrieval_embedding_model="test/model-v2", retrieval_embedding_num_dimensions=2
            )
        )
        await changed_config.add_point(point, [0, 1])
        assert await changed_config.search([0, 1])
        assert await vectors.search([1, 0, 0])

        class FixedEmbeddings:
            async def embed_point(self, _point: RetrievalPoint) -> list[float]:
                return [1, 0, 0]

            async def embed_query(self, _query: RetrievalQuery) -> list[float]:
                return [1, 0, 0]

        hybrid = HybridRetrieval(settings=settings, embedding_model=FixedEmbeddings())
        hybrid_point = RetrievalPoint(
            point_id="hybrid:point",
            content={"text": "MTRX airport route"},
        )
        await hybrid.add_point(hybrid_point)
        hybrid_hits = await hybrid.search(RetrievalQuery(content={"text": "MTRX"}), limit=3)
        hybrid_hit = next(hit for hit in hybrid_hits if hit.point_id == "hybrid:point")
        assert hybrid_hit.sources == ("bm25", "embedding")

        assert await hybrid.remove_point(hybrid_point.point_id)
        assert await bm25.remove_point(point.point_id)
        assert await vectors.search([1, 0, 0]) == []
        assert await changed_config.search([0, 1]) == []
    finally:
        request_credentials.set(None)
        await shutdown_database()
