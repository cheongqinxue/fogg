"""Retrieval data models and stable async API consumed by FOGG features."""

from __future__ import annotations

from abc import abstractmethod
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, Protocol, TypeAlias

from psycopg import AsyncConnection

from backend.memory.retrieval._models import (
    RetrievalPoint,
    RetrievalQuery,
    RetrievalScope,
    SearchHit,
    TextPoint,
)


class RetrievalProtocol(Protocol):
    """The only retrieval operations feature modules should depend on."""

    @abstractmethod
    async def add_point(self, point: RetrievalPoint) -> None:
        """Insert or replace one point, scoped by its account and point IDs."""
        ...

    @abstractmethod
    async def remove_point(self, point_id: str) -> bool:
        """Remove one account-owned point; return whether a point was removed."""
        ...

    @abstractmethod
    async def search(
        self,
        query: RetrievalQuery,
        *,
        limit: int = 10,
    ) -> Sequence[SearchHit]:
        """Return ranked references owned by the requested account."""
        ...


PreparedIndexWrite: TypeAlias = Callable[[AsyncConnection[Any]], Awaitable[None]]


class TextIndexProtocol(Protocol):
    """Prepare writes off-transaction and return ranked hits for normalized text."""

    @abstractmethod
    async def prepare_point(self, point: TextPoint) -> PreparedIndexWrite:
        """Prepare a write to run after the document is saved in the shared transaction."""
        ...

    @abstractmethod
    async def search(
        self, text: str, *, limit: int, scope: RetrievalScope | None = None
    ) -> Sequence[SearchHit]:
        """Return account-scoped hits in descending relevance order."""
        ...
