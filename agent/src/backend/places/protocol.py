"""Contract implemented by geocoding providers."""

from abc import abstractmethod
from typing import Protocol

from backend.places._models import PlaceCandidate, PlaceMention


class GeocoderUnavailable(RuntimeError):
    """A provider cannot complete the lookup because of a transient failure."""


class GeocoderRateLimited(GeocoderUnavailable):
    """The application rate limiter did not admit the provider lookup."""


class GeocoderProtocol(Protocol):
    """Return candidates from one provider for a structured place mention."""

    @abstractmethod
    async def find_candidates(self, mention: PlaceMention) -> tuple[PlaceCandidate, ...]:
        """Return an empty tuple for a miss. Raise GeocoderUnavailable for transient failure."""
        ...
