"""Async worker that runs checks and enrichment through a replaceable queue."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable

from utils.logging_config import log_event
from utils.settings import get_settings

from ideas.checks import GateFailure, GateUnavailable, check_capture
from ideas.enrichment import enrich_capture
from ideas.queue.factory import get_ideas_queue
from ideas.queue.protocol import IdeasQueue, IdeaWorkItem

logger = logging.getLogger(__name__)


class IdeasWorker:
    """Process a small number of inbox items without blocking API requests."""

    def __init__(
        self,
        queue: IdeasQueue | None = None,
        *,
        idle_seconds: float = 1.0,
        queue_warn_threshold: int | None = None,
        queue_check_interval: float | None = None,
    ) -> None:
        self.queue = queue or get_ideas_queue()
        self.idle_seconds = idle_seconds
        settings = get_settings()
        self.queue_warn_threshold = (
            settings.ideas_queue_warn_threshold
            if queue_warn_threshold is None
            else queue_warn_threshold
        )
        self.queue_check_interval = (
            settings.ideas_queue_check_interval_seconds
            if queue_check_interval is None
            else queue_check_interval
        )
        self._last_queue_check = 0.0
        self._queue_backpressure_active = False

    async def run(self, stop: asyncio.Event) -> None:
        """Poll until the service asks this worker to stop."""
        while not stop.is_set():
            try:
                await self._check_queue_backpressure()
                work = await self.queue.claim_next()
                if work is None:
                    try:
                        await asyncio.wait_for(stop.wait(), timeout=self.idle_seconds)
                    except TimeoutError:
                        pass
                    continue
                await self._process(work)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - keep the polling worker alive after failures
                log_event(
                    logger,
                    logging.ERROR,
                    "ideas.worker.failed",
                    "Ideas worker failed while claiming or processing work",
                    error_type=type(exc).__name__,
                )
                try:
                    await asyncio.wait_for(stop.wait(), timeout=self.idle_seconds)
                except TimeoutError:
                    pass

    async def _process(self, work: IdeaWorkItem) -> None:
        stage_started = time.perf_counter()
        common_fields = {
            "idea_id": str(work.idea_id),
            "stage": work.stage,
            "attempt": work.attempt,
        }
        log_event(
            logger,
            logging.DEBUG,
            "ideas.stage.started",
            "Ideas ETL stage started",
            **common_fields,
        )
        if work.stage == "check":
            try:
                result = await check_capture(work.capture)
            except GateFailure as exc:
                await self._persist_stage_result(
                    work,
                    "fail_check",
                    self.queue.fail_check(work, code=exc.code, message=str(exc)),
                )
                log_event(
                    logger,
                    logging.DEBUG,
                    "ideas.stage.failed",
                    "Idea failed quarantine checks",
                    **common_fields,
                    failure_code=exc.code,
                    duration_ms=round((time.perf_counter() - stage_started) * 1000, 3),
                )
                return
            except GateUnavailable as exc:
                await self._persist_stage_result(
                    work, "retry_check", self.queue.retry_or_fail(work, str(exc))
                )
                log_event(
                    logger,
                    logging.DEBUG,
                    "ideas.stage.retrying",
                    "Idea checks will be retried",
                    **common_fields,
                    failure_code="dependency_unavailable",
                    duration_ms=round((time.perf_counter() - stage_started) * 1000, 3),
                )
                return
            await self._persist_stage_result(
                work,
                "complete_check",
                self.queue.complete_check(
                    work,
                    source_context=result.source_context or "",
                    result=result.result,
                ),
            )
            log_event(
                logger,
                logging.DEBUG,
                "ideas.stage.passed",
                "Idea passed quarantine checks and was stored for enrichment",
                **common_fields,
                duration_ms=round((time.perf_counter() - stage_started) * 1000, 3),
            )
            return

        try:
            result = await enrich_capture(work.capture, work.source_context)
        except Exception as exc:  # noqa: BLE001 - model/provider errors are retried uniformly
            await self._persist_stage_result(
                work,
                "retry_enrichment",
                self.queue.retry_or_fail(work, "Enrichment could not be completed."),
            )
            terminal = work.attempt >= 3
            log_event(
                logger,
                logging.ERROR if terminal else logging.DEBUG,
                "ideas.stage.failed" if terminal else "ideas.stage.retrying",
                "Idea enrichment could not be completed",
                **common_fields,
                failure_code="enrichment_unavailable",
                error_type=type(exc).__name__,
                terminal=terminal,
                duration_ms=round((time.perf_counter() - stage_started) * 1000, 3),
            )
            return
        await self._persist_stage_result(
            work,
            "complete_enrichment",
            self.queue.complete_enrichment(work, result.model_dump(mode="json")),
        )
        log_event(
            logger,
            logging.DEBUG,
            "ideas.completed",
            "Idea enrichment finished and result was persisted",
            **common_fields,
            duration_ms=round((time.perf_counter() - stage_started) * 1000, 3),
        )

    async def _check_queue_backpressure(self) -> None:
        now = time.monotonic()
        if now - self._last_queue_check < self.queue_check_interval:
            return
        self._last_queue_check = now
        queued_count = await self.queue.queued_count()
        if queued_count < self.queue_warn_threshold:
            self._queue_backpressure_active = False
            return
        if not self._queue_backpressure_active:
            log_event(
                logger,
                logging.WARNING,
                "ideas.queue.backpressure",
                "Ideas ETL waiting queue reached the warning threshold",
                queued_count=queued_count,
                threshold=self.queue_warn_threshold,
            )
            self._queue_backpressure_active = True

    async def _persist_stage_result(
        self, work: IdeaWorkItem, action: str, persistence: Awaitable[None]
    ) -> None:
        """Log storage failures with the idea/stage correlation ID, then preserve the error."""
        try:
            await persistence
        except Exception as exc:
            log_event(
                logger,
                logging.ERROR,
                "ideas.stage.persistence_failed",
                "Idea stage result could not be persisted",
                idea_id=str(work.idea_id),
                stage=work.stage,
                attempt=work.attempt,
                action=action,
                error_type=type(exc).__name__,
            )
            raise


__all__ = ["IdeasWorker"]
