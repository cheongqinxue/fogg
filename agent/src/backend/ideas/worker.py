"""Ideas-specific stages on the shared background ETL worker."""

from typing import Any

from psycopg.types.json import Jsonb
from utils.settings import get_settings

from backend.database import get_pool
from backend.etl import Connection, ETLProcess, RetryStage, StageWrite
from backend.pipeline import PipelineDocument

from ._models import Idea
from .checks import GateFailure, GateUnavailable, check_capture
from .enrichment import enrich_capture


class IdeasWorker(ETLProcess):
    """Check captured content and enrich ideas that pass quarantine."""

    queue = "ideas_ingestion"

    @property
    def warn_threshold(self) -> int:
        return get_settings().ideas_queue_warn_threshold

    @property
    def queue_check_interval(self) -> float:
        return get_settings().ideas_queue_check_interval_seconds

    async def mark_started(self, conn: Connection, document: PipelineDocument) -> None:
        status = "checking" if document.stage == "check_capture" else "enriching"
        await conn.execute(
            """UPDATE ideas SET status = %s, updated_at = now()
               WHERE account_id = %s AND idea_id = %s""",
            (status, document.account_id, document.idea_id),
        )

    async def lock_source(self, conn: Connection, document: PipelineDocument) -> bool:
        cursor = await conn.execute(
            "SELECT 1 FROM ideas WHERE account_id = %s AND idea_id = %s FOR UPDATE",
            (document.account_id, document.idea_id),
        )
        return await cursor.fetchone() is not None

    async def record_failure(self, conn: Connection, document: PipelineDocument) -> None:
        status = "fail_check" if document.stage == "check_capture" else "enrichment_failed"
        await conn.execute(
            """UPDATE ideas SET status = %s, failure_reason = %s, updated_at = now()
               WHERE account_id = %s AND idea_id = %s""",
            (
                status,
                "Background processing could not be completed.",
                document.account_id,
                document.idea_id,
            ),
        )

    async def prepare(
        self, document: PipelineDocument
    ) -> tuple[str, dict[str, Any], StageWrite | None]:
        async with get_pool().connection() as conn:
            cursor = await conn.execute(
                "SELECT * FROM ideas WHERE account_id = %s AND idea_id = %s",
                (document.account_id, document.idea_id),
            )
            row = await cursor.fetchone()
        if row is None:
            return "cancelled", {}, None
        idea = Idea.model_validate(row)
        if document.stage == "check_capture":
            try:
                result = await check_capture(idea.capture)
            except GateFailure as exc:
                return (
                    "rejected",
                    {},
                    _write_check(
                        idea,
                        status="fail_check",
                        reason=str(exc),
                        result={"outcome": "failed", "code": exc.code},
                    ),
                )
            except GateUnavailable as exc:
                raise RetryStage("Capture checks unavailable") from exc
            return (
                "enrich_capture",
                {},
                _write_check(
                    idea,
                    status="pending_enrichment",
                    reason=None,
                    result=result.result,
                    source_context=result.source_context,
                ),
            )
        if document.stage != "enrich_capture":
            raise ValueError("Unknown Ideas stage")
        enriched = await enrich_capture(idea.capture, idea.source_context)

        async def write(conn: Connection) -> None:
            await conn.execute(
                """UPDATE ideas SET status = 'ready', enrichment_result = %s,
                          failure_reason = NULL, updated_at = now()
                   WHERE account_id = %s AND idea_id = %s""",
                (Jsonb(enriched.model_dump(mode="json")), idea.account_id, idea.idea_id),
            )

        return "completed", {}, write


def _write_check(
    idea: Idea,
    *,
    status: str,
    reason: str | None,
    result: dict[str, Any],
    source_context: str | None = None,
) -> StageWrite:
    async def write(conn: Connection) -> None:
        await conn.execute(
            """UPDATE ideas SET status = %s, failure_reason = %s, check_result = %s,
                      source_context = %s, updated_at = now()
               WHERE account_id = %s AND idea_id = %s""",
            (
                status,
                reason[:500] if reason else None,
                Jsonb(result),
                source_context,
                idea.account_id,
                idea.idea_id,
            ),
        )

    return write
