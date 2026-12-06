"""Shared SQL writes for the replaceable PostgreSQL retrieval adapters."""

from __future__ import annotations

from typing import Any

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb
from utils.authorization import authorized_account_id

from backend.database import get_pool
from backend.memory.retrieval._models import TextPoint


async def upsert_document(
    conn: AsyncConnection[Any],
    point: TextPoint,
) -> None:
    account_id = await authorized_account_id(connection=conn)
    await conn.execute(
        """INSERT INTO retrieval_documents
               (account_id, point_id, search_text, metadata)
           VALUES (%s, %s, %s, %s)
           ON CONFLICT (account_id, point_id) DO UPDATE SET
               search_text = EXCLUDED.search_text,
               metadata = EXCLUDED.metadata,
               updated_at = now()""",
        (account_id, point.point_id, point.text, Jsonb(dict(point.metadata))),
    )


async def delete_document(point_id: str) -> bool:
    """Delete the account-owned document and cascade to both indexes."""
    account_id = await authorized_account_id()
    async with get_pool().connection() as conn:
        cursor = await conn.execute(
            "DELETE FROM retrieval_documents WHERE account_id = %s AND point_id = %s",
            (account_id, point_id),
        )
        return cursor.rowcount > 0
