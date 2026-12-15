"""Verify the agent-side gateway exchange without any live provider requests."""

from __future__ import annotations

import json

import httpx
import pytest
from utils import provider_gateway

pytestmark = pytest.mark.unit


async def test_gateway_forwards_query_body_and_provider_auth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PROVIDER_GATEWAY_URL", "http://gateway.test")
    monkeypatch.setenv("GATEWAY_SERVICE_TOKEN", "fixture-service-token")
    calls: list[dict] = []

    def forward(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://gateway.test/v1/forward"
        assert request.method == "POST"
        assert request.headers["authorization"] == "Bearer fixture-service-token"
        calls.append(json.loads(request.content))
        return httpx.Response(429, json={"error": "upstream"}, headers={"Retry-After": "9"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(forward)) as client:
        monkeypatch.setattr(provider_gateway, "_client", client)
        response = await provider_gateway.forward_provider_request(
            "https://nominatim.openstreetmap.org/search?format=jsonv2",
            params={"q": "Otaru, Japan"},
            headers={"User-Agent": "Travel Assistant test fixture"},
        )
        assert response.status_code == 429
        assert response.json() == {"error": "upstream"}
        assert response.headers["Retry-After"] == "9"
        response = await provider_gateway.forward_provider_request(
            "https://api.tavily.com/search",
            json={"query": "Otaru"},
            headers={"Authorization": "Bearer fixture-provider-key"},
        )

    assert calls == [
        {
            "url": "https://nominatim.openstreetmap.org/search?format=jsonv2&q=Otaru%2C+Japan",
            "json": None,
            "headers": {"User-Agent": "Travel Assistant test fixture"},
        },
        {
            "url": "https://api.tavily.com/search",
            "json": {"query": "Otaru"},
            "headers": {"Authorization": "Bearer fixture-provider-key"},
        },
    ]


async def test_missing_gateway_credential_fails_without_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GATEWAY_SERVICE_TOKEN", " ")
    with pytest.raises(httpx.RequestError, match="gateway is not configured"):
        await provider_gateway.forward_provider_request("https://api.exa.ai/search", headers={})
