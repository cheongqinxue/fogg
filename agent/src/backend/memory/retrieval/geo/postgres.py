"""Find transcript messages through account-owned Places and PostGIS."""

from collections.abc import Sequence
from contextlib import nullcontext
from typing import Any, LiteralString
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from utils.authorization import authorized_account_id

from backend.database import get_pool
from backend.memory.retrieval._models import SearchHit, itinerary_point_id, message_point_id
from backend.memory.retrieval.geo._models import GeoQuery
from backend.memory.retrieval.geo.protocol import GeoIndexProtocol


class PostgresGeoIndex(GeoIndexProtocol):
    """Store links to Places and rank messages by their best geographic match."""

    async def replace_message_places(
        self, message_id: str, place_ids: Sequence[UUID], *, connection=None
    ) -> None:
        """Replace links atomically, enforcing ownership of both ends in Postgres."""
        async with (
            get_pool().connection() if connection is None else nullcontext(connection) as conn,
            conn.transaction(),
        ):
            account_id = await authorized_account_id(connection=conn)
            cursor = await conn.execute(
                """SELECT 1 FROM agent_chat_messages
                   WHERE account_id = %s AND message_id = %s FOR UPDATE""",
                (account_id, message_id),
            )
            if await cursor.fetchone() is None:
                raise LookupError("Message is not available for indexing")
            await conn.execute(
                "DELETE FROM message_places WHERE account_id = %s AND message_id = %s",
                (account_id, message_id),
            )
            await conn.execute(
                """INSERT INTO message_places (account_id, message_id, place_id)
                   SELECT %s, %s, place_id FROM unnest(%s::uuid[]) AS p(place_id)""",
                (account_id, message_id, list(dict.fromkeys(place_ids))),
            )

    async def search(
        self, query: GeoQuery, *, limit: int, exclude_message_ids: Sequence[str] = ()
    ) -> Sequence[SearchHit]:
        """Rank exact matches first, then contained or nearby places."""
        rows = await _search_places(
            query,
            limit,
            list(exclude_message_ids),
            """SELECT m.message_id, max(p.score) AS score
                   FROM matched_places p
                   JOIN message_places l USING (account_id, place_id)
                   JOIN agent_chat_messages m USING (account_id, message_id)
                   WHERE NOT (m.message_id = ANY(%(excluded)s::text[]))
                   GROUP BY m.id, m.message_id
                   ORDER BY score DESC, m.id DESC
                   LIMIT %(limit)s""",
        )
        return [
            SearchHit(
                point_id=message_point_id(row["message_id"]), score=row["score"], sources=("geo",)
            )
            for row in rows
        ]

    async def search_itineraries(
        self, query: GeoQuery, *, limit: int, exclude_versions: Sequence[UUID] = ()
    ) -> Sequence[SearchHit]:
        """Rank selected itinerary versions by their linked places."""
        rows = await _search_places(
            query,
            limit,
            list(exclude_versions),
            """SELECT l.itinerary_version_id, max(p.score) AS score
               FROM matched_places p
               JOIN itinerary_version_places l USING (account_id, place_id)
               JOIN trips t USING (account_id, trip_id)
               WHERE t.head_itinerary_version_id = l.itinerary_version_id
                 AND NOT (l.itinerary_version_id = ANY(%(excluded)s::uuid[]))
               GROUP BY l.itinerary_version_id, t.updated_at
               ORDER BY score DESC, t.updated_at DESC, l.itinerary_version_id
               LIMIT %(limit)s""",
        )
        return [
            SearchHit(
                point_id=itinerary_point_id(row["itinerary_version_id"]),
                score=row["score"],
                sources=("geo",),
            )
            for row in rows
        ]


async def _search_places(
    query: GeoQuery, limit: int, excluded: list[str] | list[UUID], select: LiteralString
) -> list[dict[str, Any]]:
    """Apply the same geographic predicates for either linked source."""
    if limit < 1:
        raise ValueError("limit must be positive")
    area = Jsonb(query.area.model_dump(mode="json")) if query.area else None
    point = Jsonb(query.nearby.point.model_dump(mode="json")) if query.nearby else None
    radius = query.nearby.radius_meters if query.nearby else None
    async with get_pool().connection() as conn, conn.cursor(row_factory=dict_row) as cursor:
        account_id = await authorized_account_id(connection=conn)
        await cursor.execute(
            """WITH target AS (
                       SELECT %(account_id)s::uuid AS account_id,
                              %(place_id)s::uuid AS place_id,
                              %(country_code)s::text AS country_code,
                              ST_GeomFromGeoJSON(%(area)s::jsonb) AS area,
                              ST_GeomFromGeoJSON(%(point)s::jsonb)::geography AS point,
                              %(radius)s::float8 AS radius
                   ), matched_places AS (
                       SELECT p.account_id, p.place_id, 2.0::float8 AS score
                       FROM target t JOIN places p
                         ON p.account_id = t.account_id AND p.place_id = t.place_id
                       UNION ALL
                       SELECT p.account_id, p.place_id, 1.5::float8
                       FROM target t JOIN places p ON p.account_id = t.account_id
                       WHERE p.country_code = t.country_code
                       UNION ALL
                       SELECT p.account_id, p.place_id, 1.0::float8
                       FROM target t JOIN places p ON p.account_id = t.account_id
                       WHERE ST_Covers(t.area, p.boundary_geometry)
                          OR (p.boundary_geometry IS NULL AND ST_Covers(t.area, p.point_geometry))
                       UNION ALL
                       SELECT p.account_id, p.place_id,
                              1.0 / (1.0 + ST_Distance(p.point_geometry::geography, t.point))
                       FROM target t JOIN places p ON p.account_id = t.account_id
                       WHERE ST_DWithin(p.point_geometry::geography, t.point, t.radius)
                   )"""
            + " "
            + select,
            {
                "account_id": account_id,
                "place_id": query.place_id,
                "country_code": query.country_code,
                "area": area,
                "point": point,
                "radius": radius,
                "limit": limit,
                "excluded": excluded,
            },
        )
        return await cursor.fetchall()
