"""Base class for Google Maps API requests (cache, quota, retry, HTTP)."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, ClassVar, Generic, TypeVar

import httpx
from pydantic import BaseModel, ConfigDict
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_exponential_jitter
from utils.authorization import request_credentials
from utils.settings import AppSettings, get_settings
from utils.user_tool_config import get_deployment_api_key, get_user_api_key

from gmaps.errors import GmapsQuotaExceededError, GoogleMapsApiError, QuotaReservationUnavailable
from gmaps.quota.caps import SKU_FREE_CAP
from gmaps.quota.store import UsageStoreProtocol, current_day, current_period, get_usage_store
from gmaps.quota.types import BillableEvent
from gmaps.requests.quota_balance import QuotaBalance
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


_http_client: httpx.AsyncClient | None = None


def get_http_client() -> httpx.AsyncClient:
    """Shared async HTTP client for Google Maps requests."""
    global _http_client
    if _http_client is None:
        _http_client = httpx.AsyncClient(timeout=httpx.Timeout(120.0))
    return _http_client


async def close_http_client() -> None:
    """Close the shared HTTP client (application shutdown)."""
    global _http_client
    if _http_client is not None:
        await _http_client.aclose()
        _http_client = None


class GoogleMapRequest(BaseModel, ABC, Generic[TResponse]):
    """One Google Maps operation: quota, cache, retry, and HTTP in ``call()``."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    _requires_quota_reservation: ClassVar[bool] = False

    @property
    @abstractmethod
    def billable_sku(self) -> BillableSKU:
        """Primary SKU for ``check_quota()``."""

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

    def _to_billable_events(self) -> list[BillableEvent]:
        return [
            BillableEvent(sku=sku.value, units=units) for sku, units in self._billable_for_attempt()
        ]

    async def check_quota(self) -> QuotaBalance:
        """Return local ``used`` and remaining ``balance`` for ``billable_sku``."""
        sku = self.billable_sku.value
        store = get_usage_store()
        totals = await store.totals()
        used = int(totals.get(sku, 0))
        cap = SKU_FREE_CAP.get(sku)
        balance = max(cap - used, 0) if cap is not None else 0
        return QuotaBalance(used=used, balance=balance)

    async def call(self) -> TResponse:
        """Run cache lookup, retryable HTTP with per-attempt billing, then cache store."""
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
                    async with self._billing_scope():
                        response = await self._do_http()
                    return self._parse_json_response(response)
        except (GmapsQuotaExceededError, QuotaReservationUnavailable):
            raise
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
            return exc.response.status_code in RETRYABLE_STATUS_CODES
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

    @staticmethod
    def _request_was_executed(exc: BaseException | None) -> bool:
        if exc is None:
            return True
        # Only failures known to happen before sending the request are safe to
        # refund. Read/write failures can occur after Google received it.
        return not isinstance(exc, (httpx.PoolTimeout, httpx.ConnectTimeout, httpx.ConnectError))

    @asynccontextmanager
    async def _billing_scope(self) -> AsyncIterator[None]:
        settings = get_settings()
        events = self._to_billable_events()
        if not events:
            yield
            return
        enforce = self._requires_quota_reservation or settings.effective_quota_enforce
        if not settings.effective_quota_tracking and not enforce:
            yield
            return

        store = get_usage_store()
        period = current_period()
        day = current_day()
        billed = False
        try:
            try:
                if enforce:
                    new_totals = await store.try_reserve(events, period=period, day=day)
                    billed = True
                    await self._log_quota_warnings(store, events, settings, new_totals, period)
                elif settings.effective_quota_tracking:
                    await store.record(events, period=period, day=day)
                    billed = True
            except (RedisConnectionError, RedisTimeoutError) as exc:
                if self._requires_quota_reservation:
                    raise QuotaReservationUnavailable(
                        "Google Maps quota could not be reserved"
                    ) from exc
                logger.exception(
                    "Redis quota store unavailable; allowing Google Maps request without reliable quota enforcement"
                )
            if settings.gmaps_quota_log and billed:
                logger.info("gmaps quota attempt -> %s", events)
            yield
        except BaseException as exc:
            if billed and not self._request_was_executed(exc):
                try:
                    await store.refund(events, period=period, day=day)
                except (RedisConnectionError, RedisTimeoutError):
                    logger.exception(
                        "Redis quota refund failed; retaining the conservative reservation"
                    )
            raise

    async def _log_quota_warnings(
        self,
        store: UsageStoreProtocol,
        events: list[BillableEvent],
        settings: AppSettings,
        new_totals: dict[str, int],
        period: str,
    ) -> None:
        ratio_threshold = settings.gmaps_quota_warn_ratio
        remaining_floor = settings.gmaps_quota_warn_remaining
        for event in events:
            cap = SKU_FREE_CAP.get(event.sku)
            if cap is None or cap <= 0:
                continue
            used = new_totals.get(event.sku, 0)
            remaining = max(cap - used, 0)
            used_ratio = used / cap
            should_warn = used_ratio >= ratio_threshold or remaining <= remaining_floor
            if not should_warn:
                continue
            if await store.quota_warning_already_logged(event.sku, period=period):
                continue
            await store.mark_quota_warning_logged(event.sku, period=period)
            logger.warning(
                "Google Maps quota threshold for %s: used %s of %s (%s remaining) — local estimate",
                event.sku,
                used,
                cap,
                remaining,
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
            snippet = (response.text or "")[:500].strip()
            if snippet:
                return f"HTTP {response.status_code} from Google Maps: {snippet}"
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
