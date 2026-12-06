"""Account-owned Places persistence."""

from contextlib import nullcontext

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from utils.authorization import authorized_account_id

from backend.database import get_pool
from backend.places._models import Place, PlaceCandidate, PlaceMention


async def find_saved_places(mention: PlaceMention) -> tuple[Place, ...]:
    """Find exact saved name matches, applying any supplied geographic qualifiers."""
    name = mention.name
    country = mention.country_code
    region = mention.parent_region
    kind = mention.kind
    async with get_pool().connection() as conn, conn.cursor(row_factory=dict_row) as cursor:
        account_id = await authorized_account_id(connection=conn)
        await cursor.execute(
            """SELECT account_id, place_id, name, country_code, parent_region, kind,
                      description, provider, provider_place_id,
                      ST_AsGeoJSON(point_geometry, 17)::jsonb AS point_geometry,
                      ST_AsGeoJSON(boundary_geometry, 17)::jsonb AS boundary_geometry
               FROM places
               WHERE account_id = %s AND lower(name) = lower(%s)
                 AND (%s::text IS NULL OR country_code = %s)
                 AND (%s::text IS NULL OR lower(parent_region) = lower(%s))
                 AND (%s::text IS NULL OR lower(kind) = lower(%s))
               ORDER BY place_id
               LIMIT 10""",
            (account_id, name, country, country, region, region, kind, kind),
        )
        return tuple(Place.model_validate(row) for row in await cursor.fetchall())


async def save_place(candidate: PlaceCandidate, *, description: str = "", connection=None) -> Place:
    """Save a confirmed place whose source permits retaining the supplied geography."""
    point = Jsonb(candidate.point.model_dump(mode="json")) if candidate.point else None
    boundary = Jsonb(candidate.boundary.model_dump(mode="json")) if candidate.boundary else None
    async with (
        get_pool().connection() if connection is None else nullcontext(connection) as conn,
        conn.cursor(row_factory=dict_row) as cursor,
    ):
        account_id = await authorized_account_id(connection=conn)
        await cursor.execute(
            """INSERT INTO places (account_id, name, country_code, parent_region, kind,
                                   description, provider, provider_place_id,
                                   point_geometry, boundary_geometry)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s,
                       ST_GeomFromGeoJSON(%s::jsonb), ST_Multi(ST_GeomFromGeoJSON(%s::jsonb)))
               ON CONFLICT (account_id, provider, provider_place_id)
               DO UPDATE SET provider_place_id = EXCLUDED.provider_place_id
               RETURNING account_id, place_id, name, country_code, parent_region, kind,
                         description, provider, provider_place_id,
                         ST_AsGeoJSON(point_geometry, 17)::jsonb AS point_geometry,
                         ST_AsGeoJSON(boundary_geometry, 17)::jsonb AS boundary_geometry""",
            (
                account_id,
                candidate.name,
                candidate.country_code,
                candidate.parent_region,
                candidate.kind,
                description,
                candidate.provider,
                candidate.provider_place_id,
                point,
                boundary,
            ),
        )
        row = await cursor.fetchone()
        assert row is not None
        return Place.model_validate(row)
