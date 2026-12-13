"""Account-owned Places persistence."""

from contextlib import nullcontext
from unicodedata import normalize

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from utils.authorization import authorized_account_id

from backend.database import get_pool
from backend.places._models import Boundary, Place, PlaceCandidate, PlaceMention


def _alias_key(alias: str) -> str:
    return normalize("NFC", " ".join(alias.split()).casefold())


async def find_saved_places(mention: PlaceMention) -> tuple[Place, ...]:
    """Find exact canonical or alternate name matches with the supplied qualifiers."""
    name = mention.name
    country = mention.country_code
    region = mention.parent_region
    kind = mention.kind
    async with get_pool().connection() as conn, conn.cursor(row_factory=dict_row) as cursor:
        account_id = await authorized_account_id(connection=conn)
        await cursor.execute(
            """WITH matches AS (
                   SELECT account_id, place_id FROM places
                   WHERE account_id = %s AND lower(name) = lower(%s)
                   UNION
                   SELECT account_id, place_id FROM place_aliases
                   WHERE account_id = %s AND alias_key = %s
               )
               SELECT account_id, place_id, name, country_code, parent_region, kind,
                      description, provider, provider_place_id,
                      ST_AsGeoJSON(point_geometry, 17)::jsonb AS point_geometry,
                      ST_AsGeoJSON(boundary_geometry, 17)::jsonb AS boundary_geometry
               FROM places JOIN matches USING (account_id, place_id)
               WHERE (%s::text IS NULL OR country_code = %s)
                 AND (%s::text IS NULL OR lower(parent_region) = lower(%s))
                 AND (%s::text IS NULL OR lower(kind) = lower(%s))
               ORDER BY place_id
               LIMIT 10""",
            (
                account_id,
                name,
                account_id,
                _alias_key(name),
                country,
                country,
                region,
                region,
                kind,
                kind,
            ),
        )
        return tuple(Place.model_validate(row) for row in await cursor.fetchall())


async def find_saved_places_in_area(*, area: Boundary) -> tuple[Place, ...]:
    """Find account-owned saved places in a resolved boundary."""
    geometry = Jsonb(area.model_dump(mode="json"))
    async with get_pool().connection() as conn, conn.cursor(row_factory=dict_row) as cursor:
        account_id = await authorized_account_id(connection=conn)
        await cursor.execute(
            """SELECT account_id, place_id, name, country_code, parent_region, kind,
                      description, provider, provider_place_id,
                      ST_AsGeoJSON(point_geometry, 17)::jsonb AS point_geometry,
                      ST_AsGeoJSON(boundary_geometry, 17)::jsonb AS boundary_geometry
               FROM places
               WHERE account_id = %s AND (
                   ST_Covers(ST_GeomFromGeoJSON(%s::jsonb), boundary_geometry)
                   OR (boundary_geometry IS NULL AND
                       ST_Covers(ST_GeomFromGeoJSON(%s::jsonb), point_geometry))
               )
               ORDER BY name, place_id LIMIT 100""",
            (account_id, geometry, geometry),
        )
        return tuple(Place.model_validate(row) for row in await cursor.fetchall())


async def save_place(candidate: PlaceCandidate, *, description: str = "", connection=None) -> Place:
    """Save a confirmed place and its permitted aliases atomically."""
    point = Jsonb(candidate.point.model_dump(mode="json")) if candidate.point else None
    boundary = Jsonb(candidate.boundary.model_dump(mode="json")) if candidate.boundary else None
    async with (
        get_pool().connection() if connection is None else nullcontext(connection) as conn,
        conn.transaction(),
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
        place = Place.model_validate(row)
        aliases: dict[str, str] = {}
        for alias in candidate.aliases:
            aliases.setdefault(_alias_key(alias), alias)
        if aliases:
            await cursor.execute(
                """INSERT INTO place_aliases (account_id, place_id, alias_key, alias)
                   SELECT %s, %s, alias_key, alias
                   FROM unnest(%s::text[], %s::text[]) AS names(alias_key, alias)
                   ON CONFLICT (account_id, place_id, alias_key) DO NOTHING""",
                (account_id, place.place_id, list(aliases), list(aliases.values())),
            )
        return place
