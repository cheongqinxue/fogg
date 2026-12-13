"""Account-independent sections returned by memory recall."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class RecalledTurn(BaseModel):
    """One user message and its next user-facing assistant reply, if present."""

    user: str | None = None
    user_message_id: str | None = None
    assistant: str | None = None
    assistant_message_id: str | None = None


class MessageSnippet(BaseModel):
    """The hit turn and its immediate conversation neighbors."""

    before: RecalledTurn | None = None
    hit: RecalledTurn
    after: RecalledTurn | None = None


class RecalledIdea(BaseModel):
    """A ready idea retrieved from the account's inbox."""

    idea_id: UUID
    title: str | None = None
    caption: str | None = None
    source_url: str


class RecalledPlace(BaseModel):
    """A place linked to or named by the recalled material."""

    place_id: UUID | None = None
    name: str
    country: str | None = None
    region: str | None = None

    @property
    def recall_key(self) -> UUID | tuple[str, str, str]:
        """Identify saved places by ID and unresolved mentions by their qualifiers."""
        return self.place_id or (
            self.name.casefold(),
            (self.country or "").casefold(),
            (self.region or "").casefold(),
        )


class MemoryRecall(BaseModel):
    """Ranked recall sections for the agent and structured event consumers."""

    messages: tuple[MessageSnippet, ...] = Field(default=(), max_length=3)
    ideas: tuple[RecalledIdea, ...] = Field(default=(), max_length=3)
    places: tuple[RecalledPlace, ...] = ()
    trips: None = None
    itineraries: None = None

    def to_agent_text(self) -> str:
        """Format the recalled evidence as readable, separately labeled sections."""
        sections = ["## Message snippets"]
        if not self.messages:
            sections.append("No matching conversation snippets.")
        for index, snippet in enumerate(self.messages, start=1):
            sections.append(f"### Snippet {index}")
            for label, turn in (
                ("Before", snippet.before),
                ("Hit", snippet.hit),
                ("After", snippet.after),
            ):
                if turn is not None:
                    sections.append(label)
                    if turn.user is not None:
                        sections[-1] += f"\nUser: {turn.user}"
                    if turn.assistant is not None:
                        sections.append(f"Assistant: {turn.assistant}")

        sections.append("## Ideas")
        if not self.ideas:
            sections.append("No matching ideas.")
        for idea in self.ideas:
            detail = "\n".join(part for part in (idea.title, idea.caption, idea.source_url) if part)
            sections.append(detail)

        sections.append("## Places")
        if not self.places:
            sections.append("No places found in the recalled material.")
        for place in self.places:
            sections.append(
                "- " + ", ".join(part for part in (place.name, place.region, place.country) if part)
            )

        sections.extend(("## Trips\nNot implemented yet.", "## Itineraries\nNot implemented yet."))
        return "\n\n".join(sections)


class RecallNotificationData(BaseModel):
    """Checkpoint notification payload, including the IDs of displayed evidence."""

    scope: Literal["checkpoint"] = "checkpoint"
    source_message_id: str | None = None
    recall: MemoryRecall


class RecallUpdate(BaseModel):
    """New evidence and any committed links searched during this turn."""

    memory: MemoryRecall | None = None
    checked_place_links: tuple[tuple[str, str], ...] = ()
