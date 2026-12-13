"""Public OSM forward geocoding for occasional, user-initiated lookups."""

import hashlib
import json
from typing import Any

import httpx
from pydantic import TypeAdapter
from redis.exceptions import RedisError
from utils.redis_client import get_async_redis_client
from utils.settings import get_settings

from backend.places._models import Boundary, PlaceCandidate, PlaceMention, Point
from backend.places.protocol import GeocoderProtocol, GeocoderUnavailable

_BOUNDARY = TypeAdapter(Boundary)
_CANDIDATES = TypeAdapter(tuple[PlaceCandidate, ...])
_RATE_KEY = "geocoding:nominatim-public:request-slot"
_CACHE_SECONDS = 7 * 24 * 60 * 60


class PublicNominatimGeocoder(GeocoderProtocol):
    """Look up public place names with a shared cache and application-wide limit."""

    async def find_candidates(self, mention: PlaceMention) -> tuple[PlaceCandidate, ...]:
        """Resolve a public place name or yield to the next provider when busy."""
        settings = get_settings()
        user_agent = settings.nominatim_public_user_agent.strip()
        if not user_agent:
            return ()
        endpoint = settings.nominatim_public_base_url.rstrip("/") + "/search"
        params = {
            "q": ", ".join(filter(None, (mention.name, mention.parent_region))),
            "format": "jsonv2",
            "addressdetails": "1",
            "polygon_geojson": "1",
            "limit": "5",
        }
        if mention.country_code:
            params["countrycodes"] = mention.country_code.lower()
        digest = hashlib.sha256(
            json.dumps([endpoint, params, mention.kind], sort_keys=True).encode()
        ).hexdigest()
        cache_key = f"geocoding:nominatim-public:results:{digest}"
        redis = get_async_redis_client(settings.redis_url)
        try:
            cached = await redis.get(cache_key)
            if cached is not None:
                return _CANDIDATES.validate_json(cached)
            if not await redis.set(_RATE_KEY, "1", nx=True, px=1100):
                raise GeocoderUnavailable("Public Nominatim is rate limited")
        except RedisError as exc:
            raise GeocoderUnavailable("Public Nominatim rate limiter is unavailable") from exc

        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(
                    endpoint, params=params, headers={"User-Agent": user_agent}
                )
                response.raise_for_status()
        except (httpx.RequestError, httpx.HTTPStatusError) as exc:
            raise GeocoderUnavailable("Public Nominatim lookup failed") from exc

        matches = tuple(
            candidate
            for result in response.json()
            if (candidate := _candidate(result, mention)) is not None
        )
        try:
            await redis.set(cache_key, _CANDIDATES.dump_json(matches), ex=_CACHE_SECONDS)
        except RedisError:
            # The request was already rate limited. The current result remains valid.
            pass
        return matches


class LocalNominatimGeocoder(GeocoderProtocol):
    """Reserved adapter for a future self-hosted Nominatim instance."""

    async def find_candidates(self, mention: PlaceMention) -> tuple[PlaceCandidate, ...]:
        """Report that the local provider is pending implementation."""
        raise NotImplementedError("Local Nominatim geocoding is not implemented")


def _candidate(result: dict[str, Any], mention: PlaceMention) -> PlaceCandidate | None:
    address = result.get("address") or {}
    country_code = (address.get("country_code") or "").upper() or None
    if mention.country_code and country_code != mention.country_code:
        return None
    raw_kind = result.get("addresstype") or result.get("type")
    kind = {
        "state": "region",
        "province": "region",
        "region": "region",
        "county": "region",
        "city": "locality",
        "town": "locality",
        "village": "locality",
        "municipality": "locality",
    }.get(raw_kind, raw_kind)
    if mention.kind and mention.kind.casefold() not in {kind, raw_kind}:
        return None
    geojson = result.get("geojson", {})
    object_type, object_id = result.get("osm_type"), result.get("osm_id")
    return PlaceCandidate(
        name=result.get("name") or result["display_name"],
        kind=kind,
        country_code=country_code,
        parent_region=next(
            (
                address[key]
                for key in ("city", "town", "county", "state")
                if address.get(key) and address[key] != result.get("name")
            ),
            None,
        ),
        provider="nominatim_public",
        provider_place_id=f"{object_type}:{object_id}" if object_type and object_id else None,
        point=Point(coordinates=(float(result["lon"]), float(result["lat"]))),
        boundary=(
            _BOUNDARY.validate_python(geojson)
            if geojson.get("type") in {"Polygon", "MultiPolygon"}
            else None
        ),
    )
