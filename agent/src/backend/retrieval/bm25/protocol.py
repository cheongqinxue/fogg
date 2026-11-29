"""Replaceable lexical-index contract."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from backend.retrieval._models import RetrievalPoint, SearchHit


class LexicalIndex(Protocol):
    """BM25 implementation contract; callers do not depend on its engine or tokenizer."""

    async def add_point(self, point: RetrievalPoint) -> None:
        """Insert or replace the lexical representation of a point."""
        ...

    async def remove_point(self, point_id: str) -> bool:
        """Remove one account-scoped lexical entry."""
        ...

    async def search(self, query_text: str, *, limit: int) -> Sequence[SearchHit]:
        """Return account-scoped lexical matches in descending BM25 order."""
        ...
