"""Google Maps request caching, retry, and gateway error handling."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Any, Generic, TypeVar

import httpx
from pydantic import BaseModel, ConfigDict
from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_exponential_jitter
from utils.authorization import request_credentials
from utils.settings import get_settings
from utils.user_tool_config import get_deployment_api_key, get_user_api_key

from gmaps.errors import GoogleMapsApiError
from gmaps.requests.sku import BillableSKU
from gmaps.response_cache import get_cached_response, set_cached_response

logger = logging.getLogger(__name__)

TResponse = TypeVar("TResponse")

RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


def requests_base_max_retries() -> int:
    """Configured retry count after the first HTTP attempt (``GMAPS_REQUESTS_BASE_MAX_RETRIES``)."""
    return get_settings().gmaps_requests_base_max_retries


def requests_base_max_attempts() -> int:
    """Total HTTP tries per ``call()`` including the first attempt."""
    return requests_base_max_retries() + 1


class GoogleMapRequest(BaseModel, ABC, Generic[TResponse]):
    """One Google Maps operation using the shared provider gateway."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    @property
    @abstractmethod
    def billable_sku(self) -> BillableSKU:
        """Identify the SKU used by the legacy quota tracker and billing checks."""

    @abstractmethod
    def _billable_for_attempt(self) -> list[tuple[BillableSKU, int]]:
        """SKU and units charged per HTTP attempt (written explicitly on each subclass)."""

    @abstractmethod
    def _cache_key(self) -> str | None:
        """Redis cache key, or None when response caching is disabled."""

    @abstractmethod
    async def _do_http(self) -> httpx.Response:
        """Perform a single HTTP attempt (no retry loop)."""

    def _to_response(self, data: dict[str, Any]) -> TResponse:
        """Map Google JSON to the generic response type."""
        return data  # type: ignore[return-value]

    async def call(self) -> TResponse:
        """Use cached results or forward through the gateway with bounded retries."""
        cache_key = self._cache_key()
        if cache_key is None:
            return self._to_response(await self._call_with_retry())
        cached = await get_cached_response(cache_key)
        if cached is not None:
            logger.debug("Google Maps cache hit: %s", cache_key)
            return self._to_response(cached)

        data = await self._call_with_retry()
        await set_cached_response(cache_key, data)
        return self._to_response(data)

    async def _call_with_retry(self) -> dict[str, Any]:
        settings = get_settings()
        try:
            async for attempt in AsyncRetrying(
                retry=retry_if_exception(self._is_retryable_error),
                stop=stop_after_attempt(requests_base_max_attempts()),
                wait=wait_exponential_jitter(
                    initial=settings.gmaps_requests_base_retry_wait_initial_seconds,
                    max=settings.gmaps_requests_base_retry_wait_max_seconds,
                ),
                before_sleep=self._before_sleep_log,
                reraise=True,
            ):
                with attempt:
                    response = await self._do_http()
                    return self._parse_json_response(response)
        except httpx.HTTPStatusError as exc:
            self._raise_google_api_error(exc)
        except Exception as exc:  # noqa: BLE001 - preserve the Maps client error contract
            self._raise_google_api_error(exc)
        raise RuntimeError("unreachable")

    def _parse_json_response(self, response: httpx.Response) -> dict[str, Any]:
        response.raise_for_status()
        data: dict[str, Any] = response.json()
        return data

    def _is_retryable_error(self, exc: BaseException) -> bool:
        if isinstance(exc, httpx.HTTPStatusError):
            code = exc.response.headers.get("X-Provider-Gateway-Error")
            return code not in {"resource_exhausted", "quota_unconfigured"} and (
                exc.response.status_code in RETRYABLE_STATUS_CODES
            )
        return isinstance(
            exc,
            (
                httpx.ConnectError,
                httpx.ReadTimeout,
                httpx.WriteTimeout,
                httpx.PoolTimeout,
                httpx.NetworkError,
            ),
        )

    def _before_sleep_log(self, retry_state: Any) -> None:
        outcome = retry_state.outcome
        if outcome is None:
            return
        exc = outcome.exception()
        if exc is None:
            return
        attempt = retry_state.attempt_number
        max_retries = requests_base_max_retries()
        logger.warning(
            "Google Maps API retry %s/%s: %s",
            attempt,
            max_retries,
            self._format_google_error(exc),
        )

    def _raise_google_api_error(self, exc: BaseException) -> dict[str, Any]:
        message = self._format_google_error(exc)
        if self._is_retryable_error(exc):
            logger.error(
                "Google Maps API failed after %s retries: %s",
                requests_base_max_retries(),
                message,
                exc_info=False,
            )
        else:
            logger.error("Google Maps API error (not retrying): %s", message, exc_info=False)
        raise GoogleMapsApiError(message) from exc

    @staticmethod
    def _format_google_error(exc: BaseException) -> str:
        if isinstance(exc, httpx.HTTPStatusError):
            response = exc.response
            if response.headers.get("X-Provider-Gateway-Error") == "resource_exhausted":
                return "Google Maps quota exhausted"
            if response.headers.get("X-Provider-Gateway-Error"):
                return f"Provider gateway failed with HTTP {response.status_code}"
            return f"HTTP {response.status_code} from Google Maps"
        return f"Google Maps request failed: {type(exc).__name__}: {exc}"

    async def _api_key_header(self) -> dict[str, str]:
        api_key = (
            (await get_user_api_key("google_maps"))
            if request_credentials.get() is not None
            else get_deployment_api_key("google_maps")
        )
        if not api_key:
            msg = "Google Maps API key is not configured for this user"
            raise RuntimeError(msg)
        return {"X-Goog-Api-Key": api_key}
