"""Canonical persisted message records."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from langchain_core.messages import BaseMessage, messages_from_dict
from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator

from backend.places import PlaceMention


class ExtractedPlaces(BaseModel):
    """Place mentions with country and regional context when known."""

    places: list[PlaceMention] = Field(max_length=12)


def _message_payload(message: BaseMessage) -> dict[str, Any]:
    return {"type": message.type, "data": message.model_dump(mode="json")}


class AgentChatMessage(BaseModel):
    """A full LangChain message and its account-owned transcript row metadata."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: int | None = None
    account_id: UUID | None = None
    message_id: str | None = None
    message: BaseMessage
    created_at: datetime | None = None

    @field_validator("message", mode="before")
    @classmethod
    def restore_message(cls, value: Any) -> BaseMessage:
        """Restore JSONB message payloads to their original LangChain subtype."""
        if isinstance(value, BaseMessage):
            return value
        if isinstance(value, dict):
            return messages_from_dict([value])[0]
        raise ValueError("Expected a LangChain message or serialized message payload")

    @field_serializer("message")
    def serialize_payload(self, message: BaseMessage) -> dict[str, Any]:
        """Write the same payload shape used by the transcript JSONB column."""
        return _message_payload(message)
