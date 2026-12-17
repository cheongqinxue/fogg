"""Read and write account-owned itinerary snapshots."""

from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb
from utils.authorization import authorized_account_id

from backend.database import get_pool
from backend.itineraries._models import (
    CreateItinerary,
    EditItinerary,
    ItineraryStep,
    ItinerarySummary,
    SavedItineraries,
    SavedItineraryVersion,
    TripItineraries,
)
from backend.pipeline import schedule


async def list_saved_itineraries() -> SavedItineraries:
    """Return trips with saved versions, with the selected version first."""
    account_id = str(await authorized_account_id())
    async with get_pool().connection() as conn:
        cursor = await conn.execute(
            """
            SELECT t.trip_id, t.name, t.starts_on, t.ends_on, t.head_itinerary_version_id,
                   v.itinerary_version_id, v.name AS itinerary_name, v.status
            FROM trips AS t
            JOIN itinerary_versions AS v ON v.trip_id = t.trip_id
            WHERE t.account_id = %s
            ORDER BY t.updated_at DESC, t.trip_id,
                     (v.itinerary_version_id = t.head_itinerary_version_id) DESC NULLS LAST,
                     v.version_number DESC
            """,
            (account_id,),
        )
        rows = await cursor.fetchall()

    trips: dict[UUID, TripItineraries] = {}
    for row in rows:
        trip_id = row["trip_id"]
        if trip_id not in trips:
            trips[trip_id] = TripItineraries(
                trip_id=trip_id,
                name=row["name"],
                starts_on=row["starts_on"],
                ends_on=row["ends_on"],
                head_itinerary_version_id=row["head_itinerary_version_id"],
                itineraries=[],
            )
        trips[trip_id].itineraries.append(
            ItinerarySummary(
                itinerary_version_id=row["itinerary_version_id"],
                name=row["itinerary_name"],
                status=row["status"],
            )
        )
    return SavedItineraries(trips=list(trips.values()))


async def create_itinerary(plan: CreateItinerary) -> SavedItineraryVersion:
    """Create a draft trip and select its first itinerary in one transaction."""
    async with get_pool().connection() as conn:
        account_id = await authorized_account_id(connection=conn)
        cursor = await conn.execute(
            """INSERT INTO trips (account_id, name, starts_on, ends_on)
               VALUES (%s, %s, %s, %s) RETURNING trip_id""",
            (account_id, plan.trip_name, plan.starts_on, plan.ends_on),
        )
        trip = await cursor.fetchone()
        assert trip is not None
        return await _save_version(conn, account_id, trip["trip_id"], plan.name, plan.steps)


async def edit_itinerary(plan: EditItinerary) -> SavedItineraryVersion | None:
    """Revise a current, owned itinerary and preserve the previous version."""
    async with get_pool().connection() as conn:
        account_id = await authorized_account_id(connection=conn)
        cursor = await conn.execute(
            """SELECT t.trip_id, v.name
               FROM trips t
               JOIN itinerary_versions v
                 ON v.trip_id = t.trip_id AND v.itinerary_version_id = t.head_itinerary_version_id
               WHERE t.account_id = %s AND t.head_itinerary_version_id = %s
               FOR UPDATE OF t""",
            (account_id, plan.itinerary_version_id),
        )
        current = await cursor.fetchone()
        if current is None:
            return None
        return await _save_version(
            conn,
            account_id,
            current["trip_id"],
            plan.name if plan.name is not None else current["name"],
            plan.steps,
            previous_version_id=plan.itinerary_version_id,
        )


async def _save_version(
    conn: AsyncConnection,
    account_id: UUID,
    trip_id: UUID,
    name: str | None,
    steps: list[ItineraryStep] | None,
    *,
    previous_version_id: UUID | None = None,
) -> SavedItineraryVersion:
    cursor = await conn.execute(
        """INSERT INTO itinerary_versions (trip_id, version_number, name)
           SELECT %s, COALESCE(MAX(version_number), 0) + 1, %s
           FROM itinerary_versions WHERE trip_id = %s
           RETURNING itinerary_version_id, trip_id, version_number, name, status""",
        (trip_id, name, trip_id),
    )
    row = await cursor.fetchone()
    assert row is not None
    version = SavedItineraryVersion.model_validate(row)
    if steps is None:
        await conn.execute(
            """INSERT INTO itinerary_version_steps (itinerary_version_id, sequence, kind, details)
               SELECT %s, sequence, kind, details FROM itinerary_version_steps
               WHERE itinerary_version_id = %s""",
            (version.itinerary_version_id, previous_version_id),
        )
    else:
        async with conn.cursor() as cursor:
            await cursor.executemany(
                """INSERT INTO itinerary_version_steps (itinerary_version_id, sequence, kind, details)
                   VALUES (%s, %s, %s, %s)""",
                [
                    (
                        version.itinerary_version_id,
                        sequence,
                        step.kind,
                        Jsonb(step.model_dump(mode="json", exclude={"kind"}, exclude_none=True)),
                    )
                    for sequence, step in enumerate(steps, start=1)
                ],
            )
    await conn.execute(
        """UPDATE trips SET head_itinerary_version_id = %s, updated_at = now()
           WHERE trip_id = %s""",
        (version.itinerary_version_id, trip_id),
    )
    await schedule(
        conn,
        "itinerary_indexing",
        str(version.itinerary_version_id),
        account_id,
        "extract_places",
        str(version.itinerary_version_id),
    )
    return version
