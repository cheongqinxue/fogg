"""Durable ETL work decoded from the queue and its working document."""

from typing import Any
from uuid import UUID

from pydantic import BaseModel


class PipelineDocument(BaseModel):
    """Current state of an account-owned source's pipeline."""

    document_id: UUID
    account_id: UUID
    message_id: str | None
    idea_id: UUID | None
    itinerary_version_id: UUID | None = None
    run_number: int
    stage: str
    stage_results: dict[str, Any]


class StageMessage(BaseModel):
    """Reference carried by a PGMQ delivery."""

    document_id: UUID
    run_number: int
    stage: str
