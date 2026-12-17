"""Itinerary summaries and validated write requests."""

from datetime import date
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, model_validator
from utils.tools import ToolInput


class ItinerarySummary(BaseModel):
    itinerary_version_id: UUID
    name: str | None
    status: Literal["valid", "broken", "superseded"]


class TripItineraries(BaseModel):
    trip_id: UUID
    name: str
    starts_on: date | None
    ends_on: date | None
    head_itinerary_version_id: UUID | None
    itineraries: list[ItinerarySummary]


class SavedItineraries(BaseModel):
    trips: list[TripItineraries]


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class ItineraryStep(ToolInput):
    """One ordered stop or movement in a proposed itinerary."""

    kind: Literal["home", "activity", "route"] = Field(
        description="home: departure or return home; activity: a planned stop; route: travel between stops."
    )
    label: Name = Field(description="Short description of the stop or route.")
    notes: str | None = Field(
        default=None, description="Optional timing, location, or planning notes."
    )


Steps = Annotated[list[ItineraryStep], Field(min_length=2)]


def _validate_home_to_home(steps: Steps) -> None:
    if steps[0].kind != "home" or steps[-1].kind != "home":
        raise ValueError("Itinerary steps must start and end at home.")


class CreateItinerary(ToolInput):
    """Save the first itinerary version for a new draft trip."""

    action: Literal["create"] = Field(
        description="Create a new draft trip and its first itinerary."
    )
    trip_name: Name = Field(description="Name of the new trip.")
    name: Name = Field(description="Name of the proposed itinerary.")
    starts_on: date | None = Field(default=None, description="Trip start date if known.")
    ends_on: date | None = Field(default=None, description="Trip end date if known.")
    steps: Steps = Field(description="Complete ordered plan from departure to return home.")

    @model_validator(mode="after")
    def validate_plan(self) -> Self:
        """Check date order and the home endpoints."""
        if self.starts_on and self.ends_on and self.ends_on < self.starts_on:
            raise ValueError("Trip end date cannot precede the start date.")
        _validate_home_to_home(self.steps)
        return self


class EditItinerary(ToolInput):
    """Save a revision of the currently selected itinerary."""

    action: Literal["edit"] = Field(description="Save a new version of the current itinerary.")
    itinerary_version_id: UUID = Field(description="Known ID of the currently selected version.")
    name: Name | None = Field(default=None, description="New itinerary name; omit to keep it.")
    steps: Steps | None = Field(
        default=None,
        description="Complete replacement plan, including home endpoints; omit to keep the steps.",
    )

    @model_validator(mode="after")
    def validate_changes(self) -> Self:
        """Require an edit and check the replacement plan if supplied."""
        if self.name is None and self.steps is None:
            raise ValueError("Supply a new name, replacement steps, or both.")
        if self.steps is not None:
            _validate_home_to_home(self.steps)
        return self


class SavedItineraryVersion(ItinerarySummary):
    """Identify the new snapshot and the trip it belongs to."""

    trip_id: UUID
    version_number: int
