"""Shared async transport for quota-controlled external provider calls."""

from __future__ import annotations

from typing import Any

import httpx

from utils.settings import get_settings

_client: httpx.AsyncClient | None = None


def _get_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(50.0, connect=3.0),
            trust_env=False,
            follow_redirects=False,
        )
    return _client


async def close_provider_gateway_client() -> None:
    """Close the shared gateway connection pool."""
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


async def forward_provider_request(
    url: str,
    *,
    headers: dict[str, str],
    json: dict[str, Any] | None = None,
    params: dict[str, str] | None = None,
    timeout: float = 50.0,
) -> httpx.Response:
    """Forward an upstream URL and payload through the standalone gateway."""
    settings = get_settings()
    gateway = settings.provider_gateway_url.rstrip("/")
    token = settings.gateway_service_token.get_secret_value().strip()
    if not gateway or not token:
        raise httpx.RequestError("Provider gateway is not configured")
    upstream = httpx.URL(url)
    if params:
        upstream = upstream.copy_merge_params(params)
    return await _get_client().post(
        f"{gateway}/v1/forward",
        json={"url": str(upstream), "json": json, "headers": headers},
        headers={"Authorization": f"Bearer {token}"},
        timeout=httpx.Timeout(timeout, connect=min(3.0, timeout)),
    )
