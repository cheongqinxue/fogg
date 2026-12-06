"""Forward geocoding with the Google Geocoding API v4."""

from typing import Any
from urllib.parse import quote

import httpx
from pydantic import Field

from gmaps.requests.base import GoogleMapRequest, get_http_client
from gmaps.requests.sku import BillableSKU


class GeocodeAddressRequest(GoogleMapRequest[dict[str, Any]]):
    """Look up coordinates using the Geocoding Essentials quota."""

    _requires_quota_reservation = True
    address: str = Field(min_length=1)
    country_code: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")

    @property
    def billable_sku(self) -> BillableSKU:
        """Return the SKU charged for forward geocoding."""
        return BillableSKU.GEOCODING

    def _billable_for_attempt(self) -> list[tuple[BillableSKU, int]]:
        return [(self.billable_sku, 1)]

    def _cache_key(self) -> None:
        return None

    @staticmethod
    def _format_google_error(exc: BaseException) -> str:
        if isinstance(exc, httpx.HTTPStatusError):
            return f"HTTP {exc.response.status_code} from Google Geocoding"
        return f"Google Geocoding request failed: {type(exc).__name__}"

    async def _do_http(self) -> httpx.Response:
        headers = await self._api_key_header()
        headers["X-Goog-FieldMask"] = (
            "results.placeId,results.location,results.addressComponents,results.types"
        )
        params = {"regionCode": self.country_code} if self.country_code else {}
        return await get_http_client().get(
            f"https://geocode.googleapis.com/v4/geocode/address/{quote(self.address, safe='')}",
            headers=headers,
            params=params,
            timeout=5.0,
        )
