"""Contract for geo retrieval over resolved Places."""

from abc import abstractmethod
from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

from backend.memory.retrieval._models import SearchHit
from backend.memory.retrieval.geo._models import GeoQuery


class GeoIndexProtocol(Protocol):
    """Index resolved message links and return ranked message references."""

    @abstractmethod
    async def replace_message_places(self, message_id: str, place_ids: Sequence[UUID]) -> None:
        """Replace the known place links for one message."""
        ...

    @abstractmethod
    async def search(
        self, query: GeoQuery, *, limit: int, exclude_message_ids: Sequence[str] = ()
    ) -> Sequence[SearchHit]:
        """Return account-scoped message hits for a resolved geographic target."""
        ...

    @abstractmethod
    async def search_itineraries(
        self, query: GeoQuery, *, limit: int, exclude_versions: Sequence[UUID] = ()
    ) -> Sequence[SearchHit]:
        """Return account-scoped selected itinerary hits for a geographic target."""
        ...
