"""Publish the selected itinerary's searchable text and place links."""

from typing import Any

from pydantic import TypeAdapter

from backend.database import get_pool
from backend.etl import Connection, ETLProcess, RetryStage, StageWrite
from backend.memory.retrieval import RetrievalPoint, create_retrieval, itinerary_point_id
from backend.messages.enrichment import extract_places, resolve_mentions
from backend.pipeline import PipelineDocument
from backend.places import GeocoderUnavailable, Place, PlaceCandidate, PlaceMention, save_place

_mentions = TypeAdapter(list[PlaceMention])
_places = TypeAdapter(list[Place | PlaceCandidate])


async def backfill_itinerary_indexing() -> None:
    """Queue current snapshots created before itinerary indexing was available."""
    async with get_pool().connection() as conn:
        await conn.execute(
            """WITH scheduled AS (
                   INSERT INTO pipeline_documents
                       (account_id, itinerary_version_id, stage, source_fingerprint)
                   SELECT account_id, head_itinerary_version_id, 'extract_places',
                          head_itinerary_version_id::text
                   FROM trips WHERE head_itinerary_version_id IS NOT NULL
                   ON CONFLICT (account_id, itinerary_version_id) DO NOTHING
                   RETURNING document_id, run_number, stage
               )
               SELECT pgmq.send('itinerary_indexing', to_jsonb(scheduled)) FROM scheduled"""
        )


def _search_text(source: dict[str, Any], steps: list[dict[str, Any]]) -> str:
    lines = [source["trip_name"]]
    if source["itinerary_name"]:
        lines.append(source["itinerary_name"])
    if source["starts_on"] or source["ends_on"]:
        lines.append(
            " – ".join(str(date) for date in (source["starts_on"], source["ends_on"]) if date)
        )
    for step in steps:
        details = step["details"]
        label = details.get("label") or details.get("name")
        notes = details.get("notes")
        if step["kind"] == "home" and not notes:
            continue
        detail = " — ".join(
            part.strip() for part in (label, notes) if isinstance(part, str) and part.strip()
        )
        if detail:
            lines.append(detail)
    return "\n".join(lines)


class ItineraryIndexing(ETLProcess):
    """Extract places, resolve them, and publish all itinerary indexes."""

    queue = "itinerary_indexing"

    async def lock_source(self, conn: Connection, document: PipelineDocument) -> bool:
        cursor = await conn.execute(
            """SELECT 1 FROM trips t JOIN itinerary_versions v USING (trip_id)
               WHERE t.account_id = %s AND v.itinerary_version_id = %s
               FOR UPDATE OF t""",
            (document.account_id, document.itinerary_version_id),
        )
        return await cursor.fetchone() is not None

    async def prepare(
        self, document: PipelineDocument
    ) -> tuple[str, dict[str, Any], StageWrite | None]:
        version_id = document.itinerary_version_id
        if version_id is None:
            raise ValueError("Itinerary indexing requires an itinerary version")
        async with get_pool().connection() as conn:
            cursor = await conn.execute(
                """SELECT t.trip_id, t.name AS trip_name, v.name AS itinerary_name,
                          t.starts_on, t.ends_on
                   FROM trips t JOIN itinerary_versions v
                     ON v.trip_id = t.trip_id AND v.itinerary_version_id = t.head_itinerary_version_id
                   WHERE t.account_id = %s AND v.itinerary_version_id = %s""",
                (document.account_id, version_id),
            )
            source = await cursor.fetchone()
            if source is None:
                return "cancelled", {}, None
            cursor = await conn.execute(
                """SELECT kind, details FROM itinerary_version_steps
                   WHERE itinerary_version_id = %s ORDER BY sequence""",
                (version_id,),
            )
            text = _search_text(source, await cursor.fetchall())

        if document.stage == "extract_places":
            return (
                "resolve_places",
                {"mentions": _mentions.dump_python(await extract_places(text), mode="json")},
                None,
            )
        if document.stage == "resolve_places":
            mentions = _mentions.validate_python(
                document.stage_results["extract_places"]["mentions"]
            )
            try:
                places = await resolve_mentions(mentions)
            except GeocoderUnavailable as exc:
                raise RetryStage("Place resolution unavailable") from exc
            return "publish_index", {"places": _places.dump_python(places, mode="json")}, None
        if document.stage != "publish_index":
            raise ValueError("Unknown itinerary indexing stage")

        places = _places.validate_python(document.stage_results["resolve_places"]["places"])
        write = await create_retrieval().prepare_point(
            RetrievalPoint(point_id=itinerary_point_id(version_id), content={"text": text})
        )

        async def publish(conn: Connection) -> None:
            cursor = await conn.execute(
                """SELECT 1 FROM trips
                   WHERE account_id = %s AND head_itinerary_version_id = %s""",
                (document.account_id, version_id),
            )
            if await cursor.fetchone() is None:
                return
            place_ids = set()
            for place in places:
                if isinstance(place, PlaceCandidate):
                    if place.provider == "google_maps":
                        if not place.provider_place_id:
                            continue
                        place = place.model_copy(update={"point": None, "boundary": None})
                    place = await save_place(place, connection=conn)
                place_ids.add(place.place_id)
            await conn.execute(
                "DELETE FROM itinerary_version_places WHERE account_id = %s AND itinerary_version_id = %s",
                (document.account_id, version_id),
            )
            await conn.execute(
                """INSERT INTO itinerary_version_places (account_id, trip_id, itinerary_version_id, place_id)
                   SELECT %s, %s, %s, place_id FROM unnest(%s::uuid[]) AS p(place_id)""",
                (document.account_id, source["trip_id"], version_id, list(place_ids)),
            )
            await write(conn)

        return "completed", {}, publish
