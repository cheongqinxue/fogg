"""Semantic text retrieval using an embedding model and vector storage."""

from collections.abc import Sequence
from typing import Any

from psycopg import AsyncConnection

from backend.memory.retrieval._models import RetrievalScope, SearchHit, TextPoint
from backend.memory.retrieval.embeddings.protocol import EmbeddingModelProtocol, VectorIndexProtocol
from backend.memory.retrieval.protocol import PreparedIndexWrite, TextIndexProtocol


class SemanticTextIndex(TextIndexProtocol):
    """Translate normalized text into vectors for indexing and search."""

    def __init__(self, model: EmbeddingModelProtocol, vectors: VectorIndexProtocol) -> None:
        self._model = model
        self._vectors = vectors

    async def prepare_point(self, point: TextPoint) -> PreparedIndexWrite:
        """Compute the embedding before opening the write transaction."""
        vector = await self._model.embed_point(point.text)

        async def write(conn: AsyncConnection[Any]) -> None:
            await self._vectors.write(conn, point.point_id, vector)

        return write

    async def search(
        self, text: str, *, limit: int, scope: RetrievalScope | None = None
    ) -> Sequence[SearchHit]:
        """Embed the query and return the closest matching references."""
        return await self._vectors.search(
            await self._model.embed_query(text), limit=limit, scope=scope
        )
