"""Public schemas for captured ideas and inbox results."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, field_validator

IdeaKind = Literal["page", "link", "image", "video", "place"]
IdeaStatus = Literal[
    "quarantined",
    "checking",
    "pending_enrichment",
    "enriching",
    "ready",
    "fail_check",
    "enrichment_failed",
]


class IdeaCapture(BaseModel):
    """A browser capture with source and surrounding media context."""

    model_config = ConfigDict(extra="forbid")

    capture_id: UUID
    kind: IdeaKind
    source_url: AnyHttpUrl
    media_url: AnyHttpUrl | None = None
    page_url: AnyHttpUrl | None = None
    page_title: str | None = Field(default=None, max_length=500)
    metadata: dict[str, str] = Field(default_factory=dict, max_length=40)
    page_context_html: str | None = Field(default=None, max_length=30_000)

    @field_validator("metadata")
    @classmethod
    def bound_metadata(cls, value: dict[str, str]) -> dict[str, str]:
        if any(len(key) > 100 or len(item) > 2_000 for key, item in value.items()):
            raise ValueError("metadata fields exceed the allowed size")
        return value


class IdeaEnrichment(BaseModel):
    """Machine-generated, source-grounded information for an idea."""

    caption: str | None = Field(default=None, max_length=2_000)
    location_name: str | None = Field(default=None, max_length=300)
    location_country: str | None = Field(default=None, max_length=100)
    confidence: float | None = Field(default=None, ge=0, le=1)


class IdeaInboxItem(BaseModel):
    """A saved idea and its user-visible processing state."""

    idea_id: UUID
    capture_id: UUID
    kind: IdeaKind
    source_url: str
    media_url: str | None = None
    page_url: str | None = None
    page_title: str | None = None
    metadata: dict[str, str] = Field(default_factory=dict)
    status: IdeaStatus
    failure_reason: str | None = None
    enrichment: IdeaEnrichment = Field(default_factory=IdeaEnrichment)
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_record(cls, row: dict[str, Any]) -> IdeaInboxItem:
        """Build the public view without exposing quarantined HTML or internal checks."""
        capture = row["capture"]
        return cls(
            idea_id=row["idea_id"],
            capture_id=capture["capture_id"],
            kind=capture["kind"],
            source_url=capture["source_url"],
            media_url=capture.get("media_url"),
            page_url=capture.get("page_url"),
            page_title=capture.get("page_title"),
            metadata=capture.get("metadata", {}),
            status=row["status"],
            failure_reason=row["failure_reason"],
            enrichment=IdeaEnrichment.model_validate(row["enrichment_result"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )


class IdeaInboxResponse(BaseModel):
    items: list[IdeaInboxItem]
    next_cursor: str | None = None


class IdeaCaptureResponse(BaseModel):
    idea: IdeaInboxItem
    created: bool
