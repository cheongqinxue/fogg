"""Exercise itinerary writes through the agent tool."""

import json

import pytest
from backend.database import get_pool
from backend.itineraries.tools import list_saved_itineraries, save_itinerary
from langchain_core.tools import ToolException
from pydantic import ValidationError


async def test_save_itinerary_requires_home_endpoints():
    with pytest.raises((ValidationError, ToolException), match="start and end at home"):
        await save_itinerary.ainvoke(
            {
                "priority": 1,
                "plan": {
                    "action": "create",
                    "trip_name": "Nagano",
                    "name": "Draft",
                    "steps": [
                        {"kind": "activity", "label": "Visit Zenkōji"},
                        {"kind": "home", "label": "Return home"},
                    ],
                },
            }
        )


@pytest.mark.integration
async def test_save_itinerary_versions_are_owned_and_preserve_history(
    isolated_storage_account, authenticated_storage_session
):
    steps = [
        {"kind": "home", "label": "Depart home"},
        {"kind": "activity", "label": "Visit Zenkōji"},
        {"kind": "home", "label": "Return home"},
    ]
    first = json.loads(
        await save_itinerary.ainvoke(
            {
                "priority": 1,
                "plan": {
                    "action": "create",
                    "trip_name": "Nagano",
                    "name": "Draft",
                    "steps": steps,
                },
            }
        )
    )
    edit = {
        "priority": 1,
        "plan": {
            "action": "edit",
            "itinerary_version_id": first["itinerary_version_id"],
            "name": "Revised",
        },
    }
    async with get_pool().connection() as conn:
        cursor = await conn.execute("INSERT INTO users DEFAULT VALUES RETURNING account_id")
        other = await cursor.fetchone()
    await authenticated_storage_session(other["account_id"])
    assert json.loads(await list_saved_itineraries.ainvoke({"priority": 1})) == {"trips": []}
    assert json.loads(await save_itinerary.ainvoke(edit))["status"] == "error"

    await authenticated_storage_session(isolated_storage_account)
    second = json.loads(await save_itinerary.ainvoke(edit))
    assert first["version_number"] == 1 and second["version_number"] == 2
    assert first["trip_id"] == second["trip_id"]
    assert json.loads(await save_itinerary.ainvoke(edit))["status"] == "error"

    (trip,) = json.loads(await list_saved_itineraries.ainvoke({"priority": 1}))["trips"]
    assert trip["head_itinerary_version_id"] == second["itinerary_version_id"]
    assert [version["name"] for version in trip["itineraries"]] == ["Revised", "Draft"]
    async with get_pool().connection() as conn:
        for version in (first, second):
            cursor = await conn.execute(
                """SELECT kind, details->>'label' AS label FROM itinerary_version_steps
                   WHERE itinerary_version_id = %s ORDER BY sequence""",
                (version["itinerary_version_id"],),
            )
            assert await cursor.fetchall() == steps
