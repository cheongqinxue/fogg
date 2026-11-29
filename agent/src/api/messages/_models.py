"""Full-message history envelopes and client display fields."""

from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel


class UiMessage(BaseModel):
    """One persisted line in the dialogue transcript."""

    id: str
    role: Literal["user", "assistant", "system", "tool", "function", "chat"]
    text: str
    timestamp: datetime
    message: dict[str, Any]


class MessageHistoryResponse(BaseModel):
    """One page, in display order from oldest to newest."""

    messages: list[UiMessage]
    has_more: bool
    next_cursor: str | None


class ClearHistoryResponse(BaseModel):
    """Result of clearing chat and checkpoint history while preserving layout."""

    cleared: bool
    transcript_messages_removed: int
    layout_preserved: bool = True
