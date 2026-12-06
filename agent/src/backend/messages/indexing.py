"""Background indexing of searchable transcript messages."""

from typing import Any

from pydantic import TypeAdapter

from backend.database import get_pool
from backend.etl import Connection, ETLProcess, RetryStage, StageWrite
from backend.memory.retrieval import RetrievalPoint, create_retrieval, message_point_id
from backend.memory.retrieval.geo import PostgresGeoIndex
from backend.messages._models import AgentChatMessage
from backend.messages.enrichment import extract_places, resolve_mentions
from backend.messages.text import searchable_text
from backend.pipeline import PipelineDocument
from backend.places import GeocoderUnavailable, Place, PlaceCandidate, PlaceMention, save_place

_mentions = TypeAdapter(list[PlaceMention])
_places = TypeAdapter(list[Place | PlaceCandidate])


class MessageIndexing(ETLProcess):
    """Extract places, resolve identity, and publish the message indexes."""

    queue = "memory_indexing"

    async def lock_source(self, conn: Connection, document: PipelineDocument) -> bool:
        cursor = await conn.execute(
            """SELECT 1 FROM agent_chat_messages
               WHERE account_id = %s AND message_id = %s FOR UPDATE""",
            (document.account_id, document.message_id),
        )
        return await cursor.fetchone() is not None

    async def prepare(
        self, document: PipelineDocument
    ) -> tuple[str, dict[str, Any], StageWrite | None]:
        if document.message_id is None:
            raise ValueError("Message indexing requires a message source")
        async with get_pool().connection() as conn:
            cursor = await conn.execute(
                """SELECT * FROM agent_chat_messages WHERE account_id = %s AND message_id = %s""",
                (document.account_id, document.message_id),
            )
            row = await cursor.fetchone()
        if row is None:
            return "cancelled", {}, None
        text = searchable_text(AgentChatMessage.model_validate(row).message)
        if not text:

            async def clear(conn: Connection) -> None:
                await conn.execute(
                    "DELETE FROM retrieval_documents WHERE account_id = %s AND point_id = %s",
                    (document.account_id, message_point_id(document.message_id)),
                )
                await PostgresGeoIndex().replace_message_places(
                    document.message_id, [], connection=conn
                )

            return "completed", {}, clear
        if document.stage == "extract_places":
            mentions = await extract_places(text)
            return (
                "resolve_places",
                {"mentions": _mentions.dump_python(mentions, mode="json")},
                None,
            )
        if document.stage == "resolve_places":
            if "extract_places" not in document.stage_results:
                return "extract_places", {}, None
            mentions = _mentions.validate_python(
                document.stage_results["extract_places"]["mentions"]
            )
            try:
                places = await resolve_mentions(mentions)
            except GeocoderUnavailable as exc:
                raise RetryStage("Place resolution unavailable") from exc
            # Google provider IDs can be retained independently of transient geometry.
            places = [
                place.model_copy(update={"point": None, "boundary": None})
                if isinstance(place, PlaceCandidate) and place.provider == "google_maps"
                else place
                for place in places
                if not (
                    isinstance(place, PlaceCandidate)
                    and place.provider == "google_maps"
                    and not place.provider_place_id
                )
            ]
            return "publish_index", {"places": _places.dump_python(places, mode="json")}, None
        if document.stage != "publish_index":
            raise ValueError("Unknown message indexing stage")
        if "resolve_places" not in document.stage_results:
            return "resolve_places", {}, None

        places = _places.validate_python(document.stage_results["resolve_places"]["places"])
        message_id = document.message_id
        write = await create_retrieval().prepare_point(
            RetrievalPoint(
                point_id=message_point_id(message_id),
                content={"text": text},
                metadata={
                    "message_id": message_id,
                    "place_mentions": document.stage_results.get("extract_places", {}).get(
                        "mentions", []
                    ),
                },
            )
        )

        async def publish(conn: Connection) -> None:
            ids = []
            for place in places:
                if isinstance(place, PlaceCandidate):
                    place = await save_place(place, connection=conn)
                ids.append(place.place_id)
            await PostgresGeoIndex().replace_message_places(message_id, ids, connection=conn)
            await write(conn)

        return "completed", {}, publish
