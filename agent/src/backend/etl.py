"""Template for durable background stages with fenced, atomic publication."""

import asyncio
import logging
import time
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
import openai
from psycopg import AsyncConnection, OperationalError, errors
from psycopg.types.json import Jsonb
from utils.authorization import job_authority
from utils.logging_config import log_event

from backend.database import get_pool
from backend.pipeline import (
    PipelineDocument,
    QueueName,
    StageMessage,
    load_document,
    owns_delivery,
    send,
)

logger = logging.getLogger(__name__)
Connection = AsyncConnection[Any]
StageWrite = Callable[[Connection], Awaitable[None]]
_RETRY_DELAYS = (5, 30)
_MAX_ATTEMPTS = len(_RETRY_DELAYS) + 1


class RetryStage(RuntimeError):
    """A pipeline dependency is temporarily unavailable."""


class ETLProcess(ABC):
    """Claim and run one stage at a time, with work outside publication transactions."""

    queue: QueueName
    idle_seconds = 1.0
    timeout_seconds = 120
    warn_threshold = 20
    queue_check_interval = 5.0

    @abstractmethod
    async def prepare(
        self, document: PipelineDocument
    ) -> tuple[str, dict[str, Any], StageWrite | None]:
        """Prepare the next state, stage output, and optional transactional write."""

    @abstractmethod
    async def lock_source(self, conn: Connection, document: PipelineDocument) -> bool:
        """Lock the source ahead of the working document, returning whether it exists."""

    async def mark_started(self, conn: Connection, document: PipelineDocument) -> None:
        """Optionally expose the active stage on the source record."""

    async def record_failure(self, conn: Connection, document: PipelineDocument) -> None:
        """Optionally update the source's user-facing processing status."""

    async def run(self, stop: asyncio.Event) -> None:
        """Poll PGMQ until service shutdown."""
        backpressure = False
        next_depth_check = 0.0
        while not stop.is_set():
            try:
                if time.monotonic() >= next_depth_check:
                    next_depth_check = time.monotonic() + self.queue_check_interval
                    async with get_pool().connection() as conn:
                        cursor = await conn.execute(
                            "SELECT queue_length FROM pgmq.metrics(%s)", (self.queue,)
                        )
                        count = (await cursor.fetchone())["queue_length"]
                    if count >= self.warn_threshold and not backpressure:
                        log_event(
                            logger,
                            logging.WARNING,
                            "etl.queue.backpressure",
                            "ETL queue reached the warning threshold",
                            pipeline=self.queue,
                            queued_count=count,
                            threshold=self.warn_threshold,
                        )
                    backpressure = count >= self.warn_threshold
                if await self.process_one():
                    continue
            except Exception as exc:  # noqa: BLE001 - a failed iteration leaves the delivery reclaimable
                log_event(
                    logger,
                    logging.ERROR,
                    "etl.worker.failed",
                    "ETL worker iteration failed",
                    pipeline=self.queue,
                    error_type=type(exc).__name__,
                )
            try:
                await asyncio.wait_for(stop.wait(), self.idle_seconds)
            except TimeoutError:
                pass

    async def process_one(self) -> bool:
        """Read, process and acknowledge one delivery, or return False when idle."""
        async with get_pool().connection() as conn:
            cursor = await conn.execute(
                "SELECT * FROM pgmq.read(%s, %s, 1)", (self.queue, self.timeout_seconds + 30)
            )
            row = await cursor.fetchone()
            if row is None:
                return False
            delivery = StageMessage.model_validate(row["message"])
            document = await load_document(conn, delivery)
            if document is not None:
                if await self.lock_source(conn, document):
                    document = await load_document(conn, delivery)
                    if document is not None and row["read_ct"] <= _MAX_ATTEMPTS:
                        await self.mark_started(conn, document)
                else:
                    document = None

        attempt = row["read_ct"]
        failure = None
        retry = False
        next_stage, output, write = "completed", {}, None
        fields = {
            "pipeline": self.queue,
            "document_id": str(delivery.document_id),
            "stage": delivery.stage,
            "attempt": attempt,
        }
        if document is not None:
            log_event(logger, logging.DEBUG, "etl.stage.started", "ETL stage started", **fields)
            if attempt > _MAX_ATTEMPTS:
                failure = "LeaseExpired"
            else:
                try:
                    with job_authority(document.account_id):
                        async with asyncio.timeout(self.timeout_seconds):
                            next_stage, output, write = await self.prepare(document)
                except Exception as exc:  # noqa: BLE001 - classify stage failure at the worker boundary
                    failure = type(exc).__name__
                    retry = attempt < _MAX_ATTEMPTS and _is_transient(exc)

        current = None
        async with get_pool().connection() as conn:
            if not await owns_delivery(conn, self.queue, row["msg_id"], attempt):
                return True
            if document is not None and await self.lock_source(conn, document):
                current = await load_document(conn, delivery)
                if current is not None:
                    if retry:
                        await conn.execute(
                            "SELECT pgmq.set_vt(%s, %s, %s)",
                            (self.queue, row["msg_id"], _RETRY_DELAYS[attempt - 1]),
                        )
                        log_event(
                            logger,
                            logging.DEBUG,
                            "etl.stage.retrying",
                            "ETL stage scheduled for retry",
                            error_type=failure,
                            **fields,
                        )
                        return True
                    if failure:
                        next_stage = "failed"
                        await self.record_failure(conn, current)
                        await conn.execute(
                            """INSERT INTO pipeline_dead_letters
                               (document_id, run_number, stage, attempts, error_type)
                               VALUES (%s, %s, %s, %s, %s)""",
                            (
                                current.document_id,
                                current.run_number,
                                current.stage,
                                min(attempt, _MAX_ATTEMPTS),
                                failure,
                            ),
                        )
                    elif write is not None:
                        with job_authority(current.account_id):
                            await write(conn)
                    await conn.execute(
                        """UPDATE pipeline_documents SET stage = %s,
                           stage_results = CASE WHEN %s IN ('completed', 'rejected', 'cancelled')
                                                THEN '{}'::jsonb ELSE stage_results || %s END
                           WHERE document_id = %s""",
                        (
                            next_stage,
                            next_stage,
                            Jsonb({current.stage: output}),
                            current.document_id,
                        ),
                    )
                    if next_stage not in {"completed", "failed", "rejected", "cancelled"}:
                        await send(
                            conn, self.queue, delivery.model_copy(update={"stage": next_stage})
                        )
            await conn.execute("SELECT pgmq.delete(%s, %s)", (self.queue, row["msg_id"]))
        if document is not None and current is not None:
            log_event(
                logger,
                logging.ERROR if failure else logging.DEBUG,
                "etl.stage.finished",
                "ETL stage finished",
                next_stage=next_stage,
                error_type=failure,
                **fields,
            )
        return True


def _is_transient(exc: Exception) -> bool:
    if isinstance(
        exc,
        (
            TimeoutError,
            RetryStage,
            OperationalError,
            errors.SerializationFailure,
            errors.DeadlockDetected,
            httpx.TransportError,
            openai.APIConnectionError,
            openai.RateLimitError,
        ),
    ):
        return True
    return isinstance(exc, (httpx.HTTPStatusError, openai.APIStatusError)) and (
        exc.response.status_code == 429 or exc.response.status_code >= 500
    )
