"""Retrieval data models and stable async API consumed by FOGG features."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from backend.retrieval._models import RetrievalPoint, RetrievalQuery, SearchHit


class Retrieval(Protocol):
    """The only retrieval operations feature modules should depend on."""

    async def add_point(self, point: RetrievalPoint) -> None:
        """Insert or replace one point, scoped by its account and point IDs."""
        ...

    async def remove_point(self, point_id: str) -> bool:
        """Remove one account-owned point; return whether a point was removed."""
        ...

    async def search(
        self,
        query: RetrievalQuery,
        *,
        limit: int = 10,
    ) -> Sequence[SearchHit]:
        """Return ranked references owned by the requested account."""
        ...
