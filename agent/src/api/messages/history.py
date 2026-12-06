"""Paginated read API for the durable, UI-facing conversation transcript."""

from __future__ import annotations

from typing import Any

from backend.messages import (
    decode_cursor,
    delete_user_messages,
    encode_cursor,
    list_messages,
    message_text,
    serialize_message,
)
from utils.checkpointing import checkpoint_thread_id

from api.messages._models import ClearHistoryResponse, MessageHistoryResponse, UiMessage


async def list_ui_messages(cursor: str | None = None) -> MessageHistoryResponse:
    """Return up to 50 persisted messages, newest page by default.

    ``cursor`` points to the oldest message in the preceding page. The next
    page contains IDs strictly older than that message. Each page is returned
    oldest → newest for direct transcript rendering.
    """
    before_id = decode_cursor(cursor) if cursor is not None else None
    rows, has_more = await list_messages(before_id)
    messages = []
    for row in rows:
        restored = row.message
        message_payload = serialize_message(restored)
        role = {"human": "user", "ai": "assistant"}.get(restored.type, restored.type)
        messages.append(
            UiMessage(
                id=str(row.id),
                role=role,
                text=message_text(restored),
                timestamp=row.created_at,
                message=message_payload,
            )
        )
    next_cursor = (
        encode_cursor(rows[0].id) if has_more and rows and rows[0].id is not None else None
    )
    return MessageHistoryResponse(messages=messages, has_more=has_more, next_cursor=next_cursor)


async def clear_ui_history(checkpointer: Any) -> ClearHistoryResponse:
    """Clear a user's LangGraph thread and UI transcript, leaving layout intact."""
    await checkpointer.adelete_thread(await checkpoint_thread_id())
    removed = await delete_user_messages()
    return ClearHistoryResponse(cleared=True, transcript_messages_removed=removed)
