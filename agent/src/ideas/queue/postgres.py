"""Postgres queue implementation isolated from the durable inbox schema."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID

from backend.database import get_pool
from psycopg.types.json import Jsonb

from ideas.queue.protocol import IdeaWorkItem, WorkStage
from ideas.schemas import IdeaCapture

_MAX_ATTEMPTS = 3
_LEASE = timedelta(minutes=5)


class PostgresIdeasQueue:
    """Claim queue-owned jobs while the ideas table remains the source of truth."""

    async def enqueue_if_missing(self, idea_id: UUID, stage: WorkStage) -> None:
        """Enqueue a stage once; safe for API retries and recovery scans."""
        async with get_pool().connection() as conn:
            await conn.execute(
                """
                INSERT INTO idea_queue_jobs (idea_id, stage)
                VALUES (%s, %s)
                ON CONFLICT (idea_id, stage) DO NOTHING
                """,
                (idea_id, stage),
            )

    async def _reconcile_unqueued_inbox_items(self) -> None:
        """Recover a saved capture if the API stopped before it enqueued the check."""
        async with get_pool().connection() as conn:
            await conn.execute(
                """
                INSERT INTO idea_queue_jobs (idea_id, stage)
                SELECT idea_id, CASE WHEN status = 'quarantined' THEN 'check' ELSE 'enrich' END
                FROM ideas
                WHERE status IN ('quarantined', 'pending_enrichment')
                ON CONFLICT (idea_id, stage) DO NOTHING
                """
            )

    async def claim_next(self) -> IdeaWorkItem | None:
        """Claim one due job, recovering expired leases and exhausted attempts."""
        await self._reconcile_unqueued_inbox_items()
        async with get_pool().connection() as conn:
            await conn.execute(
                """
                UPDATE idea_queue_jobs SET status = 'failed', locked_until = NULL,
                    updated_at = now()
                WHERE status = 'running' AND locked_until <= now() AND attempts >= %s
                """,
                (_MAX_ATTEMPTS,),
            )
            await conn.execute(
                """
                UPDATE ideas SET
                    status = CASE WHEN jobs.stage = 'check' THEN 'fail_check'
                                  ELSE 'enrichment_failed' END,
                    failure_reason = CASE WHEN jobs.stage = 'check'
                        THEN 'Checks stopped after repeated worker interruption.'
                        ELSE 'Enrichment stopped after repeated worker interruption.' END,
                    updated_at = now()
                FROM idea_queue_jobs AS jobs
                WHERE jobs.idea_id = ideas.idea_id AND jobs.status = 'failed'
                  AND jobs.attempts >= %s
                  AND ideas.status IN ('checking', 'enriching')
                """,
                (_MAX_ATTEMPTS,),
            )
            cursor = await conn.execute(
                """
                WITH candidate AS (
                    SELECT job_id FROM idea_queue_jobs
                    WHERE (status = 'queued' AND available_at <= now())
                       OR (status = 'running' AND locked_until <= now() AND attempts < %s)
                    ORDER BY available_at, created_at, job_id
                    LIMIT 1
                    FOR UPDATE SKIP LOCKED
                )
                UPDATE idea_queue_jobs AS jobs SET status = 'running',
                    attempts = jobs.attempts + 1, locked_until = now() + %s, updated_at = now()
                FROM candidate
                WHERE jobs.job_id = candidate.job_id
                RETURNING jobs.job_id, jobs.idea_id, jobs.stage, jobs.attempts
                """,
                (_MAX_ATTEMPTS, _LEASE),
            )
            job = await cursor.fetchone()
            if job is None:
                return None
            status = "checking" if job["stage"] == "check" else "enriching"
            await conn.execute(
                "UPDATE ideas SET status = %s, updated_at = now() WHERE idea_id = %s",
                (status, job["idea_id"]),
            )
            cursor = await conn.execute(
                "SELECT capture, source_context FROM ideas WHERE idea_id = %s",
                (job["idea_id"],),
            )
            idea = await cursor.fetchone()
        if idea is None:
            return None
        return IdeaWorkItem(
            idea_id=job["idea_id"],
            stage=job["stage"],
            attempt=job["attempts"],
            capture=IdeaCapture.model_validate(idea["capture"]),
            source_context=idea["source_context"],
        )

    async def queued_count(self) -> int:
        """Return the number of waiting ETL jobs, including delayed retries."""
        async with get_pool().connection() as conn:
            cursor = await conn.execute(
                "SELECT count(*) AS queued_count FROM idea_queue_jobs WHERE status = 'queued'"
            )
            row = await cursor.fetchone()
        return int(row["queued_count"])

    async def retry_or_fail(self, work: IdeaWorkItem, reason: str) -> None:
        """Return transient failures to the queue or record an exhausted failure."""
        terminal = work.attempt >= _MAX_ATTEMPTS
        delay_seconds = min(2 ** (work.attempt - 1), 30)
        status = "failed" if terminal else "queued"
        visible_status = (
            ("fail_check" if work.stage == "check" else "enrichment_failed")
            if terminal
            else ("quarantined" if work.stage == "check" else "pending_enrichment")
        )
        async with get_pool().connection() as conn:
            await conn.execute(
                """
                UPDATE idea_queue_jobs SET status = %s, available_at = now() + %s,
                    locked_until = NULL, updated_at = now()
                WHERE idea_id = %s AND stage = %s
                """,
                (
                    status,
                    timedelta(seconds=delay_seconds if not terminal else 0),
                    work.idea_id,
                    work.stage,
                ),
            )
            await conn.execute(
                """
                UPDATE ideas SET status = %s, failure_reason = %s, updated_at = now()
                WHERE idea_id = %s
                """,
                (visible_status, reason[:500] if terminal else None, work.idea_id),
            )

    async def complete_check(
        self,
        work: IdeaWorkItem,
        *,
        source_context: str,
        result: dict[str, Any],
    ) -> None:
        """Complete the gate and atomically enqueue enrichment."""
        async with get_pool().connection() as conn:
            await conn.execute(
                """
                UPDATE ideas SET status = 'pending_enrichment', check_result = %s,
                    source_context = %s, failure_reason = NULL, updated_at = now()
                WHERE idea_id = %s
                """,
                (Jsonb(result), source_context, work.idea_id),
            )
            await conn.execute(
                """
                UPDATE idea_queue_jobs SET status = 'completed', locked_until = NULL,
                    updated_at = now()
                WHERE idea_id = %s AND stage = 'check'
                """,
                (work.idea_id,),
            )
            await conn.execute(
                """
                INSERT INTO idea_queue_jobs (idea_id, stage)
                VALUES (%s, 'enrich')
                ON CONFLICT (idea_id, stage) DO NOTHING
                """,
                (work.idea_id,),
            )

    async def fail_check(self, work: IdeaWorkItem, *, code: str, message: str) -> None:
        """Persist a permanent gate failure while retaining the inbox row."""
        async with get_pool().connection() as conn:
            await conn.execute(
                """
                UPDATE ideas SET status = 'fail_check', check_result = %s,
                    failure_reason = %s, updated_at = now()
                WHERE idea_id = %s
                """,
                (Jsonb({"outcome": "failed", "code": code}), message[:500], work.idea_id),
            )
            await conn.execute(
                """
                UPDATE idea_queue_jobs SET status = 'failed', locked_until = NULL,
                    updated_at = now()
                WHERE idea_id = %s AND stage = 'check'
                """,
                (work.idea_id,),
            )

    async def complete_enrichment(self, work: IdeaWorkItem, result: dict[str, Any]) -> None:
        """Persist generated information for a passed idea and finish its job."""
        async with get_pool().connection() as conn:
            await conn.execute(
                """
                UPDATE ideas SET status = 'ready', enrichment_result = %s,
                    failure_reason = NULL, updated_at = now()
                WHERE idea_id = %s
                """,
                (Jsonb(result), work.idea_id),
            )
            await conn.execute(
                """
                UPDATE idea_queue_jobs SET status = 'completed', locked_until = NULL,
                    updated_at = now()
                WHERE idea_id = %s AND stage = 'enrich'
                """,
                (work.idea_id,),
            )


__all__ = ["PostgresIdeasQueue"]
