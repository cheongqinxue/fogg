"""Reserved adapter for self-hosted Photon."""

from backend.places._models import PlaceCandidate, PlaceMention
from backend.places.protocol import GeocoderProtocol


class LocalPhotonGeocoder(GeocoderProtocol):
    """Reserved adapter for a future self-hosted Photon instance."""

    async def find_candidates(self, mention: PlaceMention) -> tuple[PlaceCandidate, ...]:
        """Report that the local provider is pending implementation."""
        raise NotImplementedError("Local Photon geocoding is not implemented")
