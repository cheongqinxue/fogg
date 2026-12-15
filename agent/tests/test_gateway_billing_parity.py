"""Keep gateway billing fixtures in sync with the Python Maps requests."""

import json
from pathlib import Path

import pytest

from gmaps.quota.caps import SKU_FREE_CAP
from gmaps.requests.geocoding import GeocodeAddressRequest
from gmaps.requests.places import (
    PlacesAutocompleteRequest,
    PlacesGetRequest,
    PlacesSearchNearbyRequest,
    PlacesTextSearchRequest,
)
from gmaps.requests.routes import RoutesComputeRouteMatrixRequest, RoutesComputeRoutesRequest

pytestmark = pytest.mark.unit

_CASES = json.loads(
    (Path(__file__).resolve().parents[2] / "gateway/testdata/google_billing.json").read_text()
)


@pytest.mark.parametrize("case", _CASES, ids=[case["sku"] for case in _CASES])
def test_gateway_billing_case_matches_python_request(case: dict) -> None:
    """Use actual request classes to check the shared SKU, unit, and cap expectations."""
    operation = case["operation"]
    request_type, required = {
        "geocoding": (GeocodeAddressRequest, {"address": "Otaru"}),
        "autocomplete": (PlacesAutocompleteRequest, {"input": "Otaru"}),
        "text_search": (PlacesTextSearchRequest, {"text_query": "Otaru"}),
        "nearby_search": (
            PlacesSearchNearbyRequest,
            {
                "includedTypes": ["lodging"],
                "locationRestriction": {
                    "circle": {"center": {"latitude": 43, "longitude": 141}, "radius": 100}
                },
            },
        ),
        "details": (PlacesGetRequest, {"place_id": "fixture"}),
        "compute": (RoutesComputeRoutesRequest, {}),
        "matrix": (RoutesComputeRouteMatrixRequest, {}),
    }[operation]
    payload = {**required, **case["payload"]}
    if operation != "geocoding":
        payload["field_mask"] = case["field_mask"]
    request = request_type.model_validate(payload)
    assert [(sku.value, units) for sku, units in request._billable_for_attempt()] == [
        (case["sku"], case["units"])
    ]
    assert SKU_FREE_CAP[case["sku"]] == case["cap"]


def test_gateway_billing_cases_cover_all_local_caps() -> None:
    """Make a change to the known SKUs require a gateway parity case."""
    assert {case["sku"] for case in _CASES} == SKU_FREE_CAP.keys()
