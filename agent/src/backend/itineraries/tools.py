"""Agent tools for listing and saving itineraries."""

from typing import Annotated

from langchain_core.tools import tool
from pydantic import Field
from utils.tools import PrioritizedToolInput, capture_tool_io, serialize_tool_output

from backend.itineraries import (
    CreateItinerary,
    EditItinerary,
    create_itinerary,
    edit_itinerary,
)
from backend.itineraries import (
    list_saved_itineraries as read_saved_itineraries,
)

ItineraryWrite = Annotated[CreateItinerary | EditItinerary, Field(discriminator="action")]


class ListSavedItinerariesInput(PrioritizedToolInput):
    """List saved itineraries for the signed-in account."""


@tool(args_schema=ListSavedItinerariesInput)
@capture_tool_io
async def list_saved_itineraries() -> str:
    """List saved trips and itinerary versions, including each trip's current version ID."""
    return (await read_saved_itineraries()).model_dump_json()


class SaveItineraryInput(PrioritizedToolInput):
    """Choose whether to create a draft or revise a saved itinerary."""

    plan: ItineraryWrite = Field(
        description="Create a new trip itinerary or edit its current version."
    )


@tool(args_schema=SaveItineraryInput)
@capture_tool_io
async def save_itinerary(plan: ItineraryWrite) -> str:
    """Save an agreed draft or revision at the user's request.

    Avoid duplicate itineraries. Check saved itineraries and confirm before creating
    a separate copy of an existing plan. Use a known current version ID for edits.
    """
    version = (
        await create_itinerary(plan)
        if isinstance(plan, CreateItinerary)
        else await edit_itinerary(plan)
    )
    if version is None:
        return serialize_tool_output(
            {
                "status": "error",
                "message": "The itinerary version is unavailable or no longer current.",
            }
        )
    return version.model_dump_json()
