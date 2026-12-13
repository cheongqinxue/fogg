"""Public schemas for captured ideas and inbox results."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import (
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
    field_validator,
    model_validator,
)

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
    location_country_code: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    location_region: str | None = Field(default=None, max_length=300)
    location_kind: str | None = Field(default=None, max_length=100)
    confidence: float | None = Field(default=None, ge=0, le=1)


class IdeaEnrichmentResult(IdeaEnrichment):
    """Enrichment plus the worker's durable place-linking outcome."""

    location_resolution: Literal["not_requested", "not_found", "linked"] | None = None
    location_place_id: UUID | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_legacy_ambiguity(cls, value: Any) -> Any:
        """Read old ambiguous records as the current unresolved outcome."""
        if isinstance(value, dict) and value.get("location_resolution") == "ambiguous":
            return {**value, "location_resolution": "not_found"}
        return value


class PromptInjectionVerdict(BaseModel):
    """Classification of untrusted source text, allowing an uncertain verdict."""

    injection: bool | None = Field(strict=True)


class Idea(BaseModel):
    """Canonical persisted record for an account-owned idea."""

    model_config = ConfigDict(extra="forbid")

    idea_id: UUID
    account_id: UUID
    capture_id: UUID
    capture: IdeaCapture
    status: IdeaStatus
    source_context: str | None = None
    check_result: dict[str, Any] = Field(default_factory=dict)
    enrichment_result: IdeaEnrichmentResult = Field(default_factory=IdeaEnrichmentResult)
    failure_reason: str | None = None
    created_at: datetime
    updated_at: datetime

    @field_serializer("enrichment_result")
    def serialize_enrichment(self, result: IdeaEnrichmentResult) -> dict[str, Any]:
        """Preserve missing enrichment fields, including the initial empty JSON object."""
        return result.model_dump(exclude_unset=True)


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
    enrichment: IdeaEnrichmentResult = Field(default_factory=IdeaEnrichmentResult)
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_record(cls, idea: Idea) -> IdeaInboxItem:
        """Build the public view without exposing quarantined HTML or internal checks."""
        capture = idea.capture
        return cls(
            idea_id=idea.idea_id,
            capture_id=capture.capture_id,
            kind=capture.kind,
            source_url=str(capture.source_url),
            media_url=str(capture.media_url) if capture.media_url else None,
            page_url=str(capture.page_url) if capture.page_url else None,
            page_title=capture.page_title,
            metadata=capture.metadata,
            status=idea.status,
            failure_reason=idea.failure_reason,
            enrichment=idea.enrichment_result,
            created_at=idea.created_at,
            updated_at=idea.updated_at,
        )


class IdeaInboxResponse(BaseModel):
    items: list[IdeaInboxItem]
    next_cursor: str | None = None


class IdeaCaptureResponse(BaseModel):
    idea: IdeaInboxItem
    created: bool
