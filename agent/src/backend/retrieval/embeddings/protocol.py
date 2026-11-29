"""Replaceable embedding-model and vector-index contracts."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from backend.retrieval._models import RetrievalPoint, RetrievalQuery, SearchHit


class EmbeddingModel(Protocol):
    """Model adapter; provider and model ID stay behind this boundary."""

    async def embed_point(self, point: RetrievalPoint) -> Sequence[float]:
        """Embed indexed content in the configured shared vector space."""
        ...

    async def embed_query(self, query: RetrievalQuery) -> Sequence[float]:
        """Embed a query in the same vector space as indexed points."""
        ...


class VectorIndex(Protocol):
    """Storage adapter for vectors, independent of the embedding model."""

    async def add_point(self, point: RetrievalPoint, vector: Sequence[float]) -> None:
        """Insert or replace the account-scoped vector and point metadata."""
        ...

    async def remove_point(self, point_id: str) -> bool:
        """Remove one account-scoped vector."""
        ...

    async def search(self, vector: Sequence[float], *, limit: int) -> Sequence[SearchHit]:
        """Return nearest account-scoped point references."""
        ...
