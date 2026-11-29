"""Default account-scoped hybrid retrieval implementation."""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Sequence
from functools import lru_cache

from backend.database import get_pool
from utils.authorization import authorized_account_id
from backend.retrieval._models import RetrievalPoint, RetrievalQuery, SearchHit
from backend.retrieval._postgres import replace_terms, replace_vector, upsert_document
from backend.retrieval._text import payload_text, tokenize
from backend.retrieval.bm25.postgres import PostgresBM25Index
from backend.retrieval.embeddings.postgres import PostgresVectorIndex
from backend.retrieval.embeddings.sentence_transformer import SentenceTransformerEmbeddingModel
from utils.settings import AppSettings, get_settings


class HybridRetrieval:
    """Write to BM25 and vector indexes and combine results with reciprocal rank fusion."""

    def __init__(
        self,
        *,
        settings: AppSettings | None = None,
        embedding_model: SentenceTransformerEmbeddingModel | None = None,
        bm25: PostgresBM25Index | None = None,
        vectors: PostgresVectorIndex | None = None,
        rrf_constant: int = 60,
    ) -> None:
        if rrf_constant < 1:
            raise ValueError("rrf_constant must be positive")
        self.settings = settings or get_settings()
        self.embedding_model = embedding_model or SentenceTransformerEmbeddingModel(self.settings)
        self.bm25 = bm25 or PostgresBM25Index()
        self.vectors = vectors or PostgresVectorIndex(self.settings)
        self.rrf_constant = rrf_constant

    async def add_point(self, point: RetrievalPoint) -> None:
        vector = await self.embedding_model.embed_point(point)
        expected_dimensions = self.settings.retrieval_embedding_num_dimensions
        if len(vector) != expected_dimensions:
            raise ValueError(
                f"Embedding has {len(vector)} dimensions; configured for {expected_dimensions}."
            )
        text = payload_text(point.content)
        tokens = tokenize(text)
        frequencies = Counter(tokens)
        async with get_pool().connection() as conn, conn.transaction():
            await upsert_document(conn, point, text, len(tokens))
            await replace_terms(conn, point, frequencies)
            await replace_vector(
                conn,
                point,
                vector,
                model_name=self.settings.retrieval_embedding_model,
                num_dimensions=expected_dimensions,
            )

    async def remove_point(self, point_id: str) -> bool:
        account_id = await authorized_account_id()
        # The document row owns both indexes; its foreign-key cascades remove terms and vectors.
        async with get_pool().connection() as conn:
            cursor = await conn.execute(
                "DELETE FROM retrieval_documents WHERE account_id = %s AND point_id = %s",
                (account_id, point_id),
            )
            return cursor.rowcount > 0

    async def search(
        self,
        query: RetrievalQuery,
        *,
        limit: int = 10,
    ) -> Sequence[SearchHit]:
        if limit < 1:
            raise ValueError("limit must be positive")
        candidate_limit = max(limit * 4, limit)
        query_text = payload_text(query.content)
        query_vector, lexical_hits = await asyncio.gather(
            self.embedding_model.embed_query(query),
            self.bm25.search(query_text, limit=candidate_limit)
            if query_text
            else asyncio.sleep(0, result=[]),
        )
        vector_hits = await self.vectors.search(query_vector, limit=candidate_limit)
        return _reciprocal_rank_fusion(
            lexical_hits,
            vector_hits,
            limit=limit,
            rank_constant=self.rrf_constant,
        )


def _reciprocal_rank_fusion(
    *rankings: Sequence[SearchHit], limit: int, rank_constant: int = 60
) -> list[SearchHit]:
    """Merge independently scored rankings without comparing their score scales."""
    fused: dict[str, tuple[float, dict[str, object], set[str]]] = {}
    for ranking in rankings:
        for rank, hit in enumerate(ranking, start=1):
            score, metadata, sources = fused.get(hit.point_id, (0.0, dict(hit.metadata), set()))
            if not metadata and hit.metadata:
                metadata = dict(hit.metadata)
            sources.update(hit.sources)
            fused[hit.point_id] = (score + 1.0 / (rank_constant + rank), metadata, sources)
    ordered = sorted(fused.items(), key=lambda item: (-item[1][0], item[0]))[:limit]
    return [
        SearchHit(
            point_id=point_id,
            score=score,
            metadata=metadata,
            sources=tuple(sorted(sources)),
        )
        for point_id, (score, metadata, sources) in ordered
    ]


@lru_cache(maxsize=1)
def _default_retrieval() -> HybridRetrieval:
    """Share the loaded model and database adapters throughout the process."""
    return HybridRetrieval(settings=get_settings())


def create_retrieval(settings: AppSettings | None = None) -> HybridRetrieval:
    """Construct or return the process-shared default retrieval service."""
    if settings is None:
        return _default_retrieval()
    return HybridRetrieval(settings=settings)
