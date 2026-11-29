"""Engine-independent recalled facts, without presentation or account identifiers."""

from pydantic import BaseModel, ConfigDict, Field


class MemoryPoint(BaseModel):
    """One relevant recollection and its optional authoritative source reference."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    point_id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    source: str | None = None


class MemoryRecall(BaseModel):
    """Relevant points in relevance order; no matches are represented by None."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    points: tuple[MemoryPoint, ...] = Field(min_length=1)
