"""Authorized memory lookup and JSON-safe recall serialization."""

import asyncio

import httpx
from langchain_core.messages import BaseMessage, HumanMessage
from master.state import AgentState
from psycopg import OperationalError
from utils.authorization import authorized_account_id

from backend.database import get_pool
from backend.memory._models import MemoryRecall
from backend.memory.protocol import MemoryProtocol, MemoryUnavailable
from backend.memory.retrieval import RetrievalQuery, create_retrieval, fuse_rankings
from backend.memory.retrieval.geo import GeoQuery, PostgresGeoIndex
from backend.memory.store import read_ideas, read_places, read_snippets
from backend.places import Place


class _IndexedMemory:
    """Recall text and place-linked archived messages from the current account."""

    async def recall(self, state: AgentState) -> MemoryRecall | None:
        latest = next(
            (
                message
                for message in reversed(state["messages"])
                if isinstance(message, HumanMessage)
                and not message.additional_kwargs.get("lc_source")
            ),
            None,
        )
        if latest is None or not latest.text.strip():
            return None
        try:
            async with asyncio.timeout(5):
                return await self._search(latest)
        except (TimeoutError, OperationalError, httpx.HTTPError) as exc:
            raise MemoryUnavailable("Memory search dependency unavailable") from exc

    async def _search(self, latest: BaseMessage) -> MemoryRecall | None:
        text = latest.text.strip()
        async with get_pool().connection() as conn:
            account_id = await authorized_account_id(connection=conn)
            cursor = await conn.execute(
                """SELECT account_id, place_id, name, country_code, parent_region, kind,
                          description, provider, provider_place_id,
                          ST_AsGeoJSON(boundary_geometry)::jsonb AS boundary_geometry
                   FROM places AS p WHERE account_id = %s
                     AND strpos(
                       ' ' || regexp_replace(lower(%s), '[^[:alnum:]]+', ' ', 'g') || ' ',
                       ' ' || trim(regexp_replace(lower(name), '[^[:alnum:]]+', ' ', 'g')) || ' '
                     ) > 0
                     AND NOT EXISTS (
                         SELECT 1 FROM places AS other WHERE other.account_id = p.account_id
                         AND lower(other.name) = lower(p.name) AND other.place_id <> p.place_id
                     )
                   ORDER BY length(name) DESC, place_id LIMIT 4""",
                (account_id, text),
            )
            places = [Place.model_validate(row) for row in await cursor.fetchall()]
            cursor = await conn.execute(
                """SELECT 1 FROM retrieval_documents WHERE account_id = %s
                   AND point_id LIKE 'message:%%' LIMIT 1""",
                (account_id,),
            )
            has_message_index = await cursor.fetchone() is not None
        hit_ids = []
        if has_message_index:
            geo = PostgresGeoIndex()
            text_hits, *geo_hits = await asyncio.gather(
                create_retrieval().search(RetrievalQuery(content={"text": text}), limit=40),
                *(
                    geo.search(GeoQuery(place_id=p.place_id, area=p.boundary_geometry), limit=10)
                    for p in places
                ),
            )
            hit_ids = [
                hit.point_id.removeprefix("message:")
                for hit in fuse_rankings(text_hits, *geo_hits, limit=40)
                if hit.point_id.startswith("message:")
            ]

        async with get_pool().connection() as conn:
            snippets, message_ids, evidence = await read_snippets(conn, hit_ids, latest.id)
            ideas, idea_locations = await read_ideas(conn, text, [p.place_id for p in places])
            evidence.extend(
                field for idea in ideas for field in (idea.title, idea.caption) if field
            )
            evidence.extend(place.name for place in idea_locations)
            recalled_places = await read_places(
                conn, message_ids, [idea.idea_id for idea in ideas], evidence, idea_locations
            )
        if not (snippets or ideas or recalled_places):
            return None
        return MemoryRecall(messages=snippets, ideas=ideas, places=recalled_places)


def get_memory() -> MemoryProtocol:
    """Construct the configured recall engine."""
    return _IndexedMemory()


async def recall(state: AgentState) -> MemoryRecall | None:
    """Return account-scoped recollections for the current turn."""
    await authorized_account_id()
    return await get_memory().recall(state)
