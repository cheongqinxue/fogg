"""Postgres persistence for the Ideas inbox."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any
from uuid import UUID

from langchain_core.messages import HumanMessage, add_notification_metadata
from psycopg.types.json import Jsonb
from utils.authorization import authorized_account_id

from backend.database import get_pool
from backend.messages import append_message


def _capture_notification(record: Mapping[str, Any]) -> HumanMessage:
    """Describe a saved capture without inferring the user's intent from its source."""
    capture = record["capture"]
    idea_id = str(record["idea_id"])
    return add_notification_metadata(
        HumanMessage(
            f"Capture {idea_id} saved. Background ingestion checks are pending.",
            id=f"idea-captured:{idea_id}",
        ),
        source="idea_ingestion",
        data={
            "event": "idea_captured",
            "idea_id": idea_id,
            "capture_id": str(record["capture_id"]),
            "kind": capture.get("kind"),
            "status": record["status"],
            "source_url": capture.get("source_url"),
            "page_url": capture.get("page_url"),
            "media_url": capture.get("media_url"),
            "page_title": capture.get("page_title"),
        },
    )


async def create_idea(capture_id: UUID, capture: Mapping[str, Any]) -> tuple[dict[str, Any], bool]:
    """Save a capture and its timeline notification atomically; retries return the same idea."""
    account_id = str(await authorized_account_id())
    payload = dict(capture)
    async with get_pool().connection() as conn, conn.transaction():
        cursor = await conn.execute(
            """
            INSERT INTO ideas (account_id, capture_id, capture)
            VALUES (%s, %s, %s)
            ON CONFLICT (account_id, capture_id) DO NOTHING
            RETURNING *
            """,
            (account_id, capture_id, Jsonb(payload)),
        )
        row = await cursor.fetchone()
        if row is not None:
            await append_message(_capture_notification(row), connection=conn)
            return row, True
        cursor = await conn.execute(
            "SELECT * FROM ideas WHERE account_id = %s AND capture_id = %s",
            (account_id, capture_id),
        )
        row = await cursor.fetchone()
        if row is None:
            raise RuntimeError("Could not load the saved idea after an idempotent insert")
        return row, False


async def get_idea(idea_id: UUID) -> dict[str, Any] | None:
    """Return one inbox item belonging to the account."""
    account_id = str(await authorized_account_id())
    async with get_pool().connection() as conn:
        cursor = await conn.execute(
            "SELECT * FROM ideas WHERE account_id = %s AND idea_id = %s",
            (account_id, idea_id),
        )
        return await cursor.fetchone()


async def list_ideas(
    *,
    before: tuple[datetime, UUID] | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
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
        return await cursor.fetchall()
