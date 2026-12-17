"""Replaceable embedding-model and vector-index contracts."""

from __future__ import annotations

from abc import abstractmethod
from collections.abc import Sequence
from typing import Any, Protocol

from psycopg import AsyncConnection

from backend.memory.retrieval._models import RetrievalScope, SearchHit


class EmbeddingModelProtocol(Protocol):
    """Model adapter; provider and model ID stay behind this boundary."""

    @abstractmethod
    async def embed_point(self, text: str) -> Sequence[float]:
        """Embed indexed content in the configured shared vector space."""
        ...

    @abstractmethod
    async def embed_query(self, text: str) -> Sequence[float]:
        """Embed a query in the same vector space as indexed points."""
        ...


class VectorIndexProtocol(Protocol):
    """Storage adapter for vectors, independent of the embedding model."""

    @abstractmethod
    async def write(
        self, conn: AsyncConnection[Any], point_id: str, vector: Sequence[float]
    ) -> None:
        """Write the vector in the caller's document transaction."""
        ...

    @abstractmethod
    async def search(
        self, vector: Sequence[float], *, limit: int, scope: RetrievalScope | None = None
    ) -> Sequence[SearchHit]:
        """Return nearest account-scoped point references."""
        ...
