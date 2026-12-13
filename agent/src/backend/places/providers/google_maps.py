"""Translate quota-controlled Google Maps geocoding into place candidates."""

from typing import Any

from gmaps import (
    GeocodeAddressRequest,
    GmapsQuotaExceededError,
    GoogleMapsApiError,
    QuotaReservationUnavailable,
)
from utils.user_tool_config import get_tool_active_overrides

from backend.places._models import PlaceCandidate, PlaceMention, Point
from backend.places.protocol import GeocoderProtocol, GeocoderUnavailable

GOOGLE_MAPS_GEOCODING = "google_maps_geocoding"


class GoogleMapsGeocoder(GeocoderProtocol):
    """Use Google's Geocoding API only when the account has opted in."""

    async def find_candidates(self, mention: PlaceMention) -> tuple[PlaceCandidate, ...]:
        """Resolve transient coordinates through the existing Google Maps client."""
        overrides = await get_tool_active_overrides()
        if not overrides.get(GOOGLE_MAPS_GEOCODING, False):
            return ()
        try:
            response = await GeocodeAddressRequest(
                address=", ".join(filter(None, (mention.name, mention.parent_region))),
                country_code=mention.country_code,
            ).call()
        except (GoogleMapsApiError, GmapsQuotaExceededError, QuotaReservationUnavailable) as exc:
            raise GeocoderUnavailable("Google Maps geocoding is unavailable") from exc
        return tuple(
            candidate
            for result in response.get("results", ())
            if (candidate := _candidate(result, mention)) is not None
        )


def _candidate(result: dict[str, Any], mention: PlaceMention) -> PlaceCandidate | None:
    components = result.get("addressComponents", [])
    types = result.get("types", [])
    country = next((c["shortText"] for c in components if "country" in c["types"]), None)
    if mention.country_code and country != mention.country_code:
        return None
    kind = next(
        (
            mapped
            for raw, mapped in (
                ("country", "country"),
                ("administrative_area_level_1", "region"),
                ("administrative_area_level_2", "region"),
                ("locality", "locality"),
                ("sublocality", "locality"),
                ("street_address", "address"),
                ("point_of_interest", "venue"),
            )
            if raw in types
        ),
        None,
    )
    if mention.kind and mention.kind.casefold() not in {kind, *types}:
        return None
    name = next(
        (c["longText"] for c in components if set(c["types"]).intersection(types)),
        mention.name,
    )
    parent_region = next(
        (
            c["longText"]
            for c in components
            if "administrative_area_level_1" in c["types"] and c["longText"] != name
        ),
        None,
    )
    location = result["location"]
    return PlaceCandidate(
        name=name,
        country_code=country,
        kind=kind,
        parent_region=parent_region,
        provider="google_maps",
        provider_place_id=result.get("placeId"),
        point=Point(coordinates=(location["longitude"], location["latitude"])),
    )
