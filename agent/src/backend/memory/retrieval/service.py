"""Default account-scoped hybrid retrieval implementation."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from functools import lru_cache

import httpx
from utils.settings import AppSettings, get_settings

from backend.database import get_pool
from backend.memory.retrieval._models import RetrievalPoint, RetrievalQuery, SearchHit, TextPoint
from backend.memory.retrieval._postgres import delete_document, upsert_document
from backend.memory.retrieval._text import payload_text
from backend.memory.retrieval.bm25 import PostgresBM25Index
from backend.memory.retrieval.embeddings import (
    OllamaEmbeddingModel,
    PostgresVectorIndex,
    SemanticTextIndex,
)
from backend.memory.retrieval.protocol import (
    PreparedIndexWrite,
    RetrievalProtocol,
    TextIndexProtocol,
)


class HybridRetrieval(RetrievalProtocol):
    """Write to BM25 and vector indexes and combine results with reciprocal rank fusion."""

    def __init__(self, bm25: TextIndexProtocol, semantic: TextIndexProtocol) -> None:
        self._indexes = (bm25, semantic)

    async def add_point(self, point: RetrievalPoint) -> None:
        """Prepare both indexes, then publish the document and its indexes atomically."""
        write = await self.prepare_point(point)
        async with get_pool().connection() as conn, conn.transaction():
            await write(conn)

    async def prepare_point(self, point: RetrievalPoint) -> PreparedIndexWrite:
        """Prepare both indexes for publication in a caller-owned transaction."""
        prepared = TextPoint(
            point_id=point.point_id, text=payload_text(point.content), metadata=point.metadata
        )
        writes = await asyncio.gather(*(index.prepare_point(prepared) for index in self._indexes))

        async def publish(conn):
            await upsert_document(conn, prepared)
            for write in writes:
                await write(conn)

        return publish

    async def remove_point(self, point_id: str) -> bool:
        """Remove a document and its index entries."""
        return await delete_document(point_id)

    async def search(
        self,
        query: RetrievalQuery,
        *,
        limit: int = 10,
    ) -> Sequence[SearchHit]:
        """Search both indexes and fuse their ranked hits."""
        if limit < 1:
            raise ValueError("limit must be positive")
        text = payload_text(query.content)
        if not text or query.scope.point_ids == ():
            return []
        bm25, semantic = self._indexes
        lexical, dense = await asyncio.gather(
            bm25.search(text, limit=limit * 4, scope=query.scope),
            semantic.search(text, limit=limit * 4, scope=query.scope),
            return_exceptions=True,
        )
        if isinstance(lexical, BaseException):
            raise lexical
        if isinstance(dense, httpx.HTTPError):
            dense = ()
        if isinstance(dense, BaseException):
            raise dense
        return fuse_rankings(lexical, [hit for hit in dense if hit.score >= 0.65], limit=limit)


def fuse_rankings(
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
    return create_retrieval(get_settings())


def create_retrieval(settings: AppSettings | None = None) -> HybridRetrieval:
    """Construct or return the process-shared default retrieval service."""
    if settings is None:
        return _default_retrieval()
    return HybridRetrieval(
        PostgresBM25Index(),
        SemanticTextIndex(
            OllamaEmbeddingModel(settings), PostgresVectorIndex(settings, namespace="ollama:")
        ),
    )
