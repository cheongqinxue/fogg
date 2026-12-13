"""Resolve saved Places first, then consult geocoders in configured order."""

from collections.abc import Sequence

from backend.places._models import PlaceMention, PlaceResolution
from backend.places.protocol import GeocoderProtocol, GeocoderUnavailable
from backend.places.providers.google_maps import GoogleMapsGeocoder
from backend.places.providers.nominatim import PublicNominatimGeocoder
from backend.places.store import find_saved_places


async def resolve_place(
    mention: PlaceMention,
    providers: Sequence[GeocoderProtocol] | None = None,
    *,
    allow_public_nominatim: bool = False,
    require_country_match: bool = False,
) -> PlaceResolution:
    """Resolve a mention, with public Nominatim allowed only for eligible user searches."""
    if providers is None:
        providers = (
            (PublicNominatimGeocoder(), GoogleMapsGeocoder())
            if allow_public_nominatim
            else (GoogleMapsGeocoder(),)
        )
    if require_country_match:
        saved = ()
        if mention.country_code:
            exact = PlaceMention(name=mention.name, country_code=mention.country_code)
            saved = await find_saved_places(exact)
            if len(saved) > 1 and (mention.parent_region or mention.kind):
                saved = await find_saved_places(mention)
        if len(saved) == 1:
            return PlaceResolution(candidates=saved)
    else:
        saved = await find_saved_places(mention)
        if saved:
            return PlaceResolution(candidates=saved)

    last_failure: GeocoderUnavailable | None = None
    for provider in providers:
        try:
            candidates = await provider.find_candidates(mention)
        except GeocoderUnavailable as exc:
            last_failure = exc
            continue
        if candidates:
            return PlaceResolution(candidates=candidates)

    if last_failure is not None:
        raise GeocoderUnavailable("Could not complete place resolution") from last_failure
    return PlaceResolution()
