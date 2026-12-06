"""Postgres persistence for the Ideas inbox."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from langchain_core.messages import HumanMessage, add_notification_metadata
from psycopg.types.json import Jsonb
from utils.authorization import authorized_account_id

from backend.database import get_pool
from backend.messages import append_message
from backend.pipeline import schedule

from ._models import Idea, IdeaCapture


def _capture_notification(record: Idea) -> HumanMessage:
    """Describe a saved capture without inferring the user's intent from its source."""
    capture = record.capture
    idea_id = str(record.idea_id)
    return add_notification_metadata(
        HumanMessage(
            f"Capture {idea_id} saved. Background ingestion checks are pending.",
            id=f"idea-captured:{idea_id}",
        ),
        source="idea_ingestion",
        data={
            "event": "idea_captured",
            "idea_id": idea_id,
            "capture_id": str(record.capture_id),
            "kind": capture.kind,
            "status": record.status,
            "source_url": str(capture.source_url),
            "page_url": str(capture.page_url) if capture.page_url else None,
            "media_url": str(capture.media_url) if capture.media_url else None,
            "page_title": capture.page_title,
        },
    )


async def create_idea(capture: IdeaCapture) -> tuple[Idea, bool]:
    """Save a capture and its timeline notification atomically; retries return the same idea."""
    account_id = str(await authorized_account_id())
    payload = capture.model_dump(mode="json")
    async with get_pool().connection() as conn, conn.transaction():
        cursor = await conn.execute(
            """
            INSERT INTO ideas (account_id, capture_id, capture)
            VALUES (%s, %s, %s)
            ON CONFLICT (account_id, capture_id) DO NOTHING
            RETURNING *
            """,
            (account_id, capture.capture_id, Jsonb(payload)),
        )
        row = await cursor.fetchone()
        if row is not None:
            idea = Idea.model_validate(row)
            await append_message(_capture_notification(idea), connection=conn)
            await schedule(
                conn,
                "ideas_ingestion",
                str(idea.idea_id),
                account_id,
                "check_capture",
                "capture-v1",
            )
            return idea, True
        cursor = await conn.execute(
            "SELECT * FROM ideas WHERE account_id = %s AND capture_id = %s",
            (account_id, capture.capture_id),
        )
        row = await cursor.fetchone()
        if row is None:
            raise RuntimeError("Could not load the saved idea after an idempotent insert")
        return Idea.model_validate(row), False


async def get_idea(idea_id: UUID) -> Idea | None:
    """Return one inbox item belonging to the account."""
    account_id = str(await authorized_account_id())
    async with get_pool().connection() as conn:
        cursor = await conn.execute(
            "SELECT * FROM ideas WHERE account_id = %s AND idea_id = %s",
            (account_id, idea_id),
        )
        row = await cursor.fetchone()
    return Idea.model_validate(row) if row is not None else None


async def list_ideas(
    *,
    before: tuple[datetime, UUID] | None = None,
    limit: int = 50,
) -> list[Idea]:
    """Return newest inbox items, optionally before a stable keyset cursor."""
    account_id = str(await authorized_account_id())
    async with get_pool().connection() as conn:
        if before is None:
            cursor = await conn.execute(
                """
                SELECT * FROM ideas WHERE account_id = %s
                ORDER BY created_at DESC, idea_id DESC LIMIT %s
                """,
                (account_id, limit),
            )
        else:
            cursor = await conn.execute(
                """
                SELECT * FROM ideas
                WHERE account_id = %s AND (created_at, idea_id) < (%s, %s)
                ORDER BY created_at DESC, idea_id DESC LIMIT %s
                """,
                (account_id, before[0], before[1], limit),
            )
        rows = await cursor.fetchall()
    return [Idea.model_validate(row) for row in rows]
