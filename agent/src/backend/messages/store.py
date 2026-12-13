"""Account-owned serialized LangChain messages, shared by history and replay."""

from __future__ import annotations

import base64
import binascii
import logging
from collections.abc import Sequence
from contextlib import nullcontext
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from langchain_core.messages import BaseMessage, messages_from_dict
from psycopg.types.json import Jsonb
from utils.authorization import authorized_account_id

from backend.database import get_pool
from backend.messages._models import AgentChatMessage, _message_payload
from backend.messages.text import searchable_text
from backend.pipeline import schedule

logger = logging.getLogger(__name__)
PAGE_SIZE = 50
_BACKFILL_KEY = 0x464F4747
_BACKFILL_NAME = "langgraph_full_messages_v2"


def serialize_message(message: BaseMessage) -> dict[str, Any]:
    """Give an application message a stable ID and serialize all its JSON fields."""
    if not isinstance(message, BaseMessage):
        raise TypeError("Expected a LangChain BaseMessage")
    if message.id is None:
        message.id = str(uuid4())
    return _message_payload(message)


async def _write_message(
    conn, account_id: UUID, message: BaseMessage, *, created_at=None
) -> AgentChatMessage:
    payload = serialize_message(message)
    cursor = await conn.execute(
        """INSERT INTO agent_chat_messages (account_id, message_id, message, created_at)
           VALUES (%s, %s, %s, coalesce(%s, clock_timestamp()))
           ON CONFLICT (account_id, message_id) DO UPDATE SET message = EXCLUDED.message
           RETURNING id, account_id, message_id, message, created_at""",
        (account_id, message.id, Jsonb(payload), created_at),
    )
    record = AgentChatMessage.model_validate(await cursor.fetchone())
    text = searchable_text(message)
    if text:
        await schedule(
            conn,
            "memory_indexing",
            record.message_id,
            account_id,
            "extract_places",
            sha256(text.encode()).hexdigest(),
        )
    else:
        cleared = await conn.execute(
            "DELETE FROM pipeline_documents WHERE account_id = %s AND message_id = %s",
            (account_id, record.message_id),
        )
        if cleared.rowcount:
            await conn.execute(
                "DELETE FROM retrieval_documents WHERE account_id = %s AND point_id = 'message:' || %s",
                (account_id, record.message_id),
            )
            await conn.execute(
                "DELETE FROM message_places WHERE account_id = %s AND message_id = %s",
                (account_id, record.message_id),
            )
    return record


async def append_messages(
    messages: Sequence[BaseMessage], *, connection=None
) -> list[AgentChatMessage]:
    """Save complete messages atomically; replaying their IDs updates rather than duplicates.

    An optional connection joins a caller-owned transaction without committing it.
    Identity always comes from request credentials, including within that transaction.
    """
    account_id = await authorized_account_id(connection=connection)
    if not messages:
        return []
    async with (
        get_pool().connection() if connection is None else nullcontext(connection) as conn,
        conn.transaction(),
    ):
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s::text, %s))",
            (account_id, _BACKFILL_KEY),
        )
        return [await _write_message(conn, account_id, message) for message in messages]


async def append_message(message: BaseMessage, *, connection=None) -> AgentChatMessage:
    """Save one full message, including notification metadata, under the current account."""
    return (await append_messages([message], connection=connection))[0]


async def load_message_chain() -> list[BaseMessage]:
    """Rebuild the authenticated account's complete chain in persisted order."""
    account_id = await authorized_account_id()
    async with get_pool().connection() as conn:
        cursor = await conn.execute(
            "SELECT message FROM agent_chat_messages WHERE account_id = %s ORDER BY id",
            (account_id,),
        )
        rows = await cursor.fetchall()
    return messages_from_dict([row["message"] for row in rows])


def message_text(message: Any) -> str:
    """Extract plain display text from a LangChain message's content."""
    content = getattr(message, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            part if isinstance(part, str) else part["text"]
            for part in content
            if isinstance(part, str)
            or (isinstance(part, dict) and isinstance(part.get("text"), str))
        )
    return ""


def _checkpoint_time(snapshot: Any) -> datetime:
    timestamp = snapshot.checkpoint.get("ts")
    if isinstance(timestamp, str):
        parsed = datetime.fromisoformat(timestamp)
        return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed
    return datetime.now(UTC)


def _message_key(message: Any) -> tuple[str, str | None, str]:
    return (
        str(getattr(message, "type", type(message).__name__)),
        getattr(message, "id", None),
        message_text(message),
    )


def _legacy_rows(snapshots: list[Any]) -> list[tuple[BaseMessage, datetime]]:
    """Rebuild message order and approximate per-message checkpoint timestamps."""
    if not snapshots:
        return []
    latest_messages = list(
        snapshots[0].checkpoint.get("channel_values", {}).get("messages") or [],
    )
    assigned_times: list[datetime | None] = [None] * len(latest_messages)
    newer_messages = latest_messages
    newer_time = _checkpoint_time(snapshots[0])

    for older_snapshot in snapshots[1:]:
        older_messages = list(
            older_snapshot.checkpoint.get("channel_values", {}).get("messages") or [],
        )
        older_keys = [_message_key(message) for message in older_messages]
        newer_keys = [_message_key(message) for message in newer_messages]
        common_prefix = 0
        while (
            common_prefix < len(older_keys)
            and common_prefix < len(newer_keys)
            and older_keys[common_prefix] == newer_keys[common_prefix]
        ):
            common_prefix += 1
        for index in range(common_prefix, min(len(newer_messages), len(assigned_times))):
            if assigned_times[index] is None:
                assigned_times[index] = newer_time
        newer_messages = older_messages
        newer_time = _checkpoint_time(older_snapshot)

    for index in range(min(len(newer_messages), len(assigned_times))):
        if assigned_times[index] is None:
            assigned_times[index] = newer_time

    fallback_time = _checkpoint_time(snapshots[-1])
    rows: list[tuple[BaseMessage, datetime]] = []
    for index, message in enumerate(latest_messages):
        if (
            isinstance(message, BaseMessage)
            and message.additional_kwargs.get("lc_source") != "memory_recall"
        ):
            rows.append((message, assigned_times[index] or fallback_time))
    return rows


async def backfill_checkpoint_transcripts(checkpointer: Any) -> int:
    """Import full checkpoint messages once, preserving types and approximate timestamps."""
    imported = 0
    async with get_pool().connection() as conn:
        await conn.execute("SELECT pg_advisory_lock(%s)", (_BACKFILL_KEY,))
        await conn.commit()
        try:
            cursor = await conn.execute(
                "SELECT 1 FROM agent_chat_migrations WHERE migration_key = %s", (_BACKFILL_NAME,)
            )
            if await cursor.fetchone():
                return 0
            await conn.commit()
            async with checkpointer.conn.connection() as checkpoint_conn:
                cursor = await checkpoint_conn.execute(
                    "SELECT DISTINCT thread_id FROM checkpoints WHERE checkpoint_ns = '' ORDER BY thread_id"
                )
                threads = [row["thread_id"] for row in await cursor.fetchall()]
            for thread_id in threads:
                cursor = await conn.execute(
                    """SELECT account_id FROM users
                       WHERE legacy_subject = %s OR account_id::text = %s
                       ORDER BY (legacy_subject = %s) DESC NULLS LAST LIMIT 1""",
                    (thread_id, thread_id, thread_id),
                )
                account = await cursor.fetchone()
                if account is None:
                    continue
                account_id = account["account_id"]
                await conn.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s::text, %s))",
                    (account_id, _BACKFILL_KEY),
                )
                snapshots = [
                    snapshot
                    async for snapshot in checkpointer.alist(
                        {"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}}
                    )
                ]
                for index, (message, timestamp) in enumerate(_legacy_rows(snapshots)):
                    if message.id is None:
                        message.id = str(
                            uuid5(NAMESPACE_URL, f"fogg:{account_id}:checkpoint:{index}")
                        )
                    await _write_message(conn, account_id, message, created_at=timestamp)
                    imported += 1
                await conn.commit()
            await conn.execute(
                "INSERT INTO agent_chat_migrations (migration_key) VALUES (%s) ON CONFLICT DO NOTHING",
                (_BACKFILL_NAME,),
            )
            await conn.commit()
        except BaseException:
            await conn.rollback()
            raise
        finally:
            await conn.execute("SELECT pg_advisory_unlock(%s)", (_BACKFILL_KEY,))
            await conn.commit()
    return imported


async def list_messages(before_id: int | None = None) -> tuple[list[AgentChatMessage], bool]:
    """Load the newest page, or the page immediately older than ``before_id``."""
    account_id = await authorized_account_id()
    async with get_pool().connection() as conn:
        if before_id is None:
            cursor = await conn.execute(
                """SELECT id, account_id, message_id, message, created_at FROM agent_chat_messages
                   WHERE account_id = %s ORDER BY id DESC LIMIT %s""",
                (account_id, PAGE_SIZE + 1),
            )
        else:
            cursor = await conn.execute(
                """SELECT id, account_id, message_id, message, created_at FROM agent_chat_messages
                   WHERE account_id = %s AND id < %s ORDER BY id DESC LIMIT %s""",
                (account_id, before_id, PAGE_SIZE + 1),
            )
        rows = await cursor.fetchall()
    has_more = len(rows) > PAGE_SIZE
    return [AgentChatMessage.model_validate(row) for row in reversed(rows[:PAGE_SIZE])], has_more


async def delete_user_messages() -> int:
    """Delete transcript rows for one user without touching its layout."""
    account_id = await authorized_account_id()
    async with get_pool().connection() as conn:
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s::text, %s))",
            (account_id, _BACKFILL_KEY),
        )
        cursor = await conn.execute(
            "DELETE FROM agent_chat_messages WHERE account_id = %s", (account_id,)
        )
        await conn.commit()
    return cursor.rowcount or 0


async def truncate_messages() -> int:
    """Delete all transcript rows (development reset)."""
    async with get_pool().connection() as conn:
        cursor = await conn.execute("SELECT COUNT(*) AS n FROM agent_chat_messages")
        row = await cursor.fetchone()
        count = int(row["n"])
        await conn.execute("DELETE FROM agent_chat_messages")
        await conn.commit()
    return count


def encode_cursor(message_id: int) -> str:
    """Encode the oldest row ID as a compact opaque page cursor."""
    return base64.urlsafe_b64encode(str(message_id).encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> int:
    """Decode a cursor; reject malformed or nonpositive IDs."""
    try:
        message_id = int(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
    except (ValueError, UnicodeDecodeError, binascii.Error) as exc:
        raise ValueError("Invalid message cursor") from exc
    if message_id <= 0:
        raise ValueError("Invalid message cursor")
    return message_id
