"""In-process Google Maps client (request-class API)."""

from gmaps.errors import GmapsQuotaExceededError, GoogleMapsApiError, QuotaReservationUnavailable
from gmaps.requests import (
    BillableSKU,
    GeocodeAddressRequest,
    PlacesAutocompleteRequest,
    PlacesGetRequest,
    PlacesSearchNearbyRequest,
    PlacesTextSearchRequest,
    QuotaBalance,
    RoutesComputeRouteMatrixRequest,
    RoutesComputeRoutesRequest,
)
from gmaps.requests.base import close_http_client

__all__ = [
    "BillableSKU",
    "GeocodeAddressRequest",
    "GmapsQuotaExceededError",
    "GoogleMapsApiError",
    "PlacesAutocompleteRequest",
    "PlacesGetRequest",
    "PlacesSearchNearbyRequest",
    "PlacesTextSearchRequest",
    "QuotaBalance",
    "QuotaReservationUnavailable",
    "RoutesComputeRouteMatrixRequest",
    "RoutesComputeRoutesRequest",
    "close_http_client",
]
