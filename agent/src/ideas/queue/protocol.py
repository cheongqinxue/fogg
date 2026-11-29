"""Queue contract consumed by the ideas workflow worker."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID

from ideas._models import IdeaCapture

WorkStage = Literal["check", "enrich"]


@dataclass(frozen=True)
class IdeaWorkItem:
    idea_id: UUID
    stage: WorkStage
    attempt: int
    capture: IdeaCapture
    source_context: str | None


class IdeasQueue(Protocol):
    async def enqueue_if_missing(self, idea_id: UUID, stage: WorkStage) -> None: ...

    async def complete_check(
        self, work: IdeaWorkItem, *, source_context: str, result: dict
    ) -> None: ...

    async def fail_check(self, work: IdeaWorkItem, *, code: str, message: str) -> None: ...

    async def complete_enrichment(self, work: IdeaWorkItem, result: dict) -> None: ...

    async def claim_next(self) -> IdeaWorkItem | None: ...

    async def queued_count(self) -> int: ...

    async def retry_or_fail(self, work: IdeaWorkItem, reason: str) -> None: ...
