"""Pydantic data models shared by retrieval adapters and callers."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class RetrievalPoint(BaseModel):
    """A searchable reference to authoritative account-owned content.

    `content` is an adapter-neutral payload. Retrieval prepares the searchable representation
    without making callers depend on a particular model.
    The original entity remains in its owning backend table; this contract does not imply copying
    that entity into the retrieval index.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    point_id: str = Field(min_length=1)
    content: Mapping[str, Any]
    metadata: Mapping[str, Any] = Field(default_factory=dict)


class RetrievalScope(BaseModel):
    """Limit candidate point identities before any index ranks them."""

    point_ids: tuple[str, ...] | None = None
    point_prefix: str = ""


class RetrievalQuery(BaseModel):
    """Model-independent text or multimodal search input."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    content: Mapping[str, Any]
    scope: RetrievalScope = Field(default_factory=RetrievalScope)


class SearchHit(BaseModel):
    """A ranked point reference; fetch complete content from its owning backend."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    point_id: str
    score: float
    metadata: Mapping[str, Any] = Field(default_factory=dict)
    sources: tuple[str, ...] = ()


class TextPoint(BaseModel):
    """An identity-agnostic document prepared for text retrieval."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    point_id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    metadata: Mapping[str, Any] = Field(default_factory=dict)


def message_point_id(message_id: str) -> str:
    """Return the retrieval ID shared by all indexes for a transcript message."""
    return f"message:{message_id}"


def itinerary_point_id(version_id: UUID) -> str:
    """Return the point ID shared by indexes for an itinerary snapshot."""
    return f"itinerary:{version_id}"
