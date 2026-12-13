"""Resolve saved Places first, then consult geocoders in configured order."""

from collections.abc import Sequence

from tenacity import AsyncRetrying, retry_if_exception_type, stop_after_attempt, wait_random

from backend.places._models import PlaceLinkContext, PlaceMention, PlaceResolution
from backend.places.geolm import rank_candidates
from backend.places.protocol import GeocoderProtocol, GeocoderRateLimited, GeocoderUnavailable
from backend.places.providers.google_maps import GoogleMapsGeocoder
from backend.places.providers.nominatim import PublicNominatimGeocoder
from backend.places.store import find_saved_places


async def resolve_place(
    mention: PlaceMention,
    providers: Sequence[GeocoderProtocol] | None = None,
    *,
    allow_public_nominatim: bool = False,
    require_country_match: bool = False,
    context: PlaceLinkContext | None = None,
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
    else:
        saved = await find_saved_places(mention)
    if saved:
        if len(saved) > 1 and context is not None:
            return await rank_candidates(context, mention, saved)
        return PlaceResolution(candidates=saved)

    # Give every eligible provider a chance before retrying past the 1.1s Redis slot.
    return await AsyncRetrying(
        retry=retry_if_exception_type(GeocoderRateLimited),
        stop=stop_after_attempt(2),
        wait=wait_random(1.1, 1.2),
        reraise=True,
    )(_search_providers, providers, mention, context)


async def _search_providers(
    providers: Sequence[GeocoderProtocol],
    mention: PlaceMention,
    context: PlaceLinkContext | None,
) -> PlaceResolution:
    last_failure: GeocoderUnavailable | None = None
    rate_limit_failure: GeocoderRateLimited | None = None
    for provider in providers:
        try:
            candidates = await provider.find_candidates(mention)
        except GeocoderRateLimited as exc:
            rate_limit_failure = exc
            continue
        except GeocoderUnavailable as exc:
            last_failure = exc
            continue
        if candidates:
            if context is not None:
                return await rank_candidates(context, mention, candidates)
            return PlaceResolution(candidates=candidates)

    if rate_limit_failure is not None:
        raise rate_limit_failure
    if last_failure is not None:
        raise GeocoderUnavailable("Could not complete place resolution") from last_failure
    return PlaceResolution()
