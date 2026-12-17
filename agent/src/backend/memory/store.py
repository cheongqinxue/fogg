"""Read authoritative snippets, ideas, places, and itineraries for recall."""

from typing import Any
from uuid import UUID

from langchain_core.messages import messages_from_dict
from psycopg import AsyncConnection
from utils.authorization import authorized_account_id

from backend.memory._models import (
    MessageSnippet,
    RecalledIdea,
    RecalledItinerary,
    RecalledPlace,
    RecalledTurn,
)
from backend.messages.text import searchable_text

Connection = AsyncConnection[Any]
_EXCERPT_SIZE = 750


async def read_message_place_links(
    conn: Connection, message_ids: list[str]
) -> list[tuple[str, UUID]]:
    """Read committed place links for the supplied messages in the active account."""
    if not message_ids:
        return []
    account_id = await authorized_account_id(connection=conn)
    cursor = await conn.execute(
        """SELECT message_id, place_id FROM message_places
           WHERE account_id = %s AND message_id = ANY(%s::text[])
           ORDER BY message_id, place_id""",
        (account_id, message_ids),
    )
    return [(row["message_id"], row["place_id"]) for row in await cursor.fetchall()]


async def read_snippets(
    conn: Connection, hit_ids: list[str], current_message_id: str | None, excluded_ids: set[str]
) -> tuple[list[MessageSnippet], set[str], list[str]]:
    """Read up to three distinct hit turns and their immediate neighbors."""
    if not hit_ids:
        return [], set(), []
    account_id = await authorized_account_id(connection=conn)
    cursor = await conn.execute(
        """WITH cutoff AS (
               SELECT coalesce(
                   (SELECT id FROM agent_chat_messages WHERE account_id = %(account)s
                    AND message_id = %(current)s),
                   9223372036854775807
               ) AS id
           ), archive AS NOT MATERIALIZED (
               SELECT m.id, m.message_id, m.message
               FROM agent_chat_messages m CROSS JOIN cutoff c
               WHERE m.account_id = %(account)s AND m.id < c.id
           ), humans AS NOT MATERIALIZED (
               SELECT id FROM archive WHERE message->>'type' = 'human'
               AND message #>> '{data,additional_kwargs,lc_source}' IS NULL
           ), centers AS (
               SELECT center.id, min(hits.rank) AS rank
               FROM unnest(%(hits)s::text[]) WITH ORDINALITY AS hits(message_id, rank)
               JOIN archive m USING (message_id)
               CROSS JOIN LATERAL (
                   SELECT id FROM humans WHERE id <= m.id ORDER BY id DESC LIMIT 1
               ) center
               GROUP BY center.id ORDER BY rank
           ), neighbors AS (
               SELECT c.id AS center, c.rank, previous.id AS before, following.id AS after,
                      following.end_id
               FROM centers c
               LEFT JOIN LATERAL (
                   SELECT id FROM humans WHERE id < c.id ORDER BY id DESC LIMIT 1
               ) previous ON true
               LEFT JOIN LATERAL (
                   SELECT id, lead(id) OVER (ORDER BY id) AS end_id
                   FROM (SELECT id FROM humans WHERE id > c.id ORDER BY id LIMIT 2) next_turns
                   ORDER BY id LIMIT 1
               ) following ON true
           )
           SELECT n.center, n.before, n.after, m.id, m.message_id, m.message
           FROM neighbors n JOIN archive m
               ON m.id >= coalesce(n.before, n.center)
               AND (n.end_id IS NULL OR m.id < n.end_id)
           WHERE m.message->>'type' IN ('human', 'ai')
           ORDER BY n.rank, m.id""",
        {"account": account_id, "current": current_message_id, "hits": hit_ids},
    )
    groups: dict[int, list[dict[str, Any]]] = {}
    for row in await cursor.fetchall():
        groups.setdefault(row["center"], []).append(row)

    snippets = []
    message_ids = set()
    evidence = []
    for center, rows in groups.items():
        before, after = rows[0]["before"], rows[0]["after"]
        turns = {}
        snippet_ids = set()
        snippet_evidence = []
        omitted = excluded_ids | message_ids
        for label, start, end in (
            ("before", before, center),
            ("hit", center, after),
            ("after", after, None),
        ):
            if start is None:
                continue
            turn_rows = [r for r in rows if r["id"] >= start and (end is None or r["id"] < end)]
            user: str | None = searchable_text(messages_from_dict([turn_rows[0]["message"]])[0])
            if not user:
                continue
            user_message_id = turn_rows[0]["message_id"]
            assistant = assistant_message_id = None
            for row in turn_rows[1:]:
                if row["message"]["type"] != "ai":
                    continue
                text = searchable_text(messages_from_dict([row["message"]])[0])
                if text:
                    assistant = text
                    assistant_message_id = row["message_id"]
                    break
            if user_message_id in omitted:
                user = user_message_id = None
            if assistant_message_id in omitted:
                assistant = assistant_message_id = None
            if user_message_id or assistant_message_id:
                snippet_ids.update(mid for mid in (user_message_id, assistant_message_id) if mid)
                snippet_evidence.extend(text for text in (user, assistant) if text)
                turns[label] = RecalledTurn(
                    user=user[:_EXCERPT_SIZE] if user else None,
                    user_message_id=user_message_id,
                    assistant=assistant[:_EXCERPT_SIZE] if assistant else None,
                    assistant_message_id=assistant_message_id,
                )
        if "hit" in turns:
            snippets.append(MessageSnippet(**turns))
            message_ids.update(snippet_ids)
            evidence.extend(snippet_evidence)
            if len(snippets) == 3:
                break
    return snippets, message_ids, evidence


async def read_ideas(
    conn: Connection,
    text: str,
    place_ids: list[UUID],
    country_codes: list[str],
    excluded_ids: set[UUID],
) -> tuple[list[RecalledIdea], list[RecalledPlace]]:
    """Rank ready ideas and return extracted location hints for unlinked ideas."""
    account_id = await authorized_account_id(connection=conn)
    cursor = await conn.execute(
        """WITH terms AS (
               SELECT to_tsquery('english', string_agg(quote_literal(term), ' | ')) AS query
               FROM unnest(tsvector_to_array(to_tsvector('english', %s))) AS term
           ), candidates AS (
               SELECT i.idea_id, i.account_id, i.updated_at, i.capture->>'page_title' AS title,
                      i.capture->>'source_url' AS source_url,
                      i.enrichment_result->>'caption' AS caption,
                      i.enrichment_result->>'location_name' AS location,
                      i.enrichment_result->>'location_country' AS country,
                      EXISTS (SELECT 1 FROM idea_places p WHERE p.account_id = i.account_id
                          AND p.idea_id = i.idea_id AND p.place_id = ANY(%s::uuid[]))
                          OR EXISTS (SELECT 1 FROM idea_places ip JOIN places p
                              USING (account_id, place_id)
                              WHERE ip.account_id = i.account_id AND ip.idea_id = i.idea_id
                                AND p.country_code = ANY(%s::text[])) AS geo
               FROM ideas i WHERE i.account_id = %s AND i.status = 'ready'
                 AND NOT (i.idea_id = ANY(%s::uuid[]))
           ), ranked AS (
               SELECT c.*, ts_rank(to_tsvector('english',
                   concat_ws(' ', c.title, c.caption, c.location, c.country)), t.query) AS score
               FROM candidates c CROSS JOIN terms t
           )
           SELECT idea_id, title, source_url, caption, location, country,
                  EXISTS (SELECT 1 FROM idea_places ip
                          WHERE ip.account_id = r.account_id AND ip.idea_id = r.idea_id)
                    AS has_place_link
           FROM ranked r
           WHERE geo OR score > 0
           ORDER BY geo DESC, score DESC NULLS LAST, updated_at DESC, idea_id LIMIT 3""",
        (text, place_ids, country_codes, account_id, list(excluded_ids)),
    )
    rows = await cursor.fetchall()
    return (
        [
            RecalledIdea(
                idea_id=r["idea_id"],
                title=r["title"],
                caption=r["caption"],
                source_url=r["source_url"],
            )
            for r in rows
        ],
        [
            RecalledPlace(name=r["location"], country=r["country"])
            for r in rows
            if r["location"] and not r["has_place_link"]
        ],
    )


async def indexed_itinerary_points(
    conn: Connection, excluded_versions: set[UUID]
) -> tuple[str, ...]:
    """Return searchable point IDs for the account's unseen selected itinerary versions."""
    account_id = await authorized_account_id(connection=conn)
    cursor = await conn.execute(
        """SELECT d.point_id FROM trips t
           JOIN retrieval_documents d ON d.account_id = t.account_id
               AND d.point_id = 'itinerary:' || t.head_itinerary_version_id::text
           WHERE t.account_id = %s AND NOT (t.head_itinerary_version_id = ANY(%s::uuid[]))""",
        (account_id, list(excluded_versions)),
    )
    return tuple(row["point_id"] for row in await cursor.fetchall())


async def read_itineraries(
    conn: Connection, text: str, excluded_versions: set[UUID], ranked_versions: list[UUID]
) -> list[RecalledItinerary]:
    """Hydrate ranked current versions and use text matching while indexing is pending."""
    account_id = await authorized_account_id(connection=conn)
    cursor = await conn.execute(
        """WITH terms AS (
               SELECT to_tsquery('english', string_agg(quote_literal(term), ' | ')) AS query
               FROM unnest(tsvector_to_array(to_tsvector('english', %s))) AS term
           ), ordered AS (
               SELECT %s::uuid[] AS ids
           ), ranked AS (
               SELECT t.trip_id, t.name AS trip_name, t.starts_on, t.ends_on, t.updated_at,
                      v.itinerary_version_id, v.name AS itinerary_name,
                      steps.step_previews, steps.step_count,
                      array_position(ordered.ids, v.itinerary_version_id) AS rank,
                      ts_rank(
                          setweight(to_tsvector('english', concat_ws(' ', t.name, v.name)), 'A') ||
                          setweight(to_tsvector('english', coalesce(steps.step_text, '')), 'B'),
                          terms.query
                      ) AS score
               FROM trips t
               JOIN itinerary_versions v
                   ON v.trip_id = t.trip_id AND v.itinerary_version_id = t.head_itinerary_version_id
               CROSS JOIN terms CROSS JOIN ordered
               CROSS JOIN LATERAL (
                   SELECT string_agg(concat_ws(' ', details->>'label', details->>'name',
                                               details->>'notes'), ' ') AS step_text,
                          coalesce(
                              (array_agg(left(concat_ws(': ', kind,
                                  nullif(concat_ws(' — ', coalesce(details->>'label', details->>'name'),
                                                     details->>'notes'), '')), 200)
                                  ORDER BY sequence))[1:8],
                              ARRAY[]::text[]
                          ) AS step_previews,
                          count(*) AS step_count
                   FROM itinerary_version_steps s
                   WHERE s.itinerary_version_id = v.itinerary_version_id
               ) steps
               WHERE t.account_id = %s AND NOT (v.itinerary_version_id = ANY(%s::uuid[]))
                 AND (v.itinerary_version_id = ANY(ordered.ids) OR NOT EXISTS (
                     SELECT 1 FROM retrieval_documents d
                     WHERE d.account_id = t.account_id
                       AND d.point_id = 'itinerary:' || v.itinerary_version_id::text
                 ))
           )
           SELECT trip_id, trip_name, starts_on, ends_on, itinerary_version_id,
                  itinerary_name, step_previews, step_count
           FROM ranked WHERE rank IS NOT NULL OR score > 0
           ORDER BY rank NULLS LAST, score DESC, updated_at DESC, itinerary_version_id LIMIT 3""",
        (text, ranked_versions, account_id, list(excluded_versions)),
    )
    return [RecalledItinerary.model_validate(row) for row in await cursor.fetchall()]


async def read_places(
    conn: Connection,
    message_ids: set[str],
    idea_ids: list[UUID],
    evidence: list[str],
    idea_locations: list[RecalledPlace],
) -> list[RecalledPlace]:
    """Collect explicit links and unambiguous saved names mentioned in recalled text."""
    account_id = await authorized_account_id(connection=conn)
    cursor = await conn.execute(
        """WITH mentioned AS (
               SELECT ' ' || trim(regexp_replace(lower(text), '[^[:alnum:]]+', ' ', 'g'))
                      || ' ' AS text FROM unnest(%s::text[]) AS text
           ), candidates AS (
               SELECT place_id, name, country_code, parent_region,
                      trim(regexp_replace(lower(name), '[^[:alnum:]]+', ' ', 'g')) AS term
               FROM places WHERE account_id = %s
           )
           SELECT p.place_id, p.name, p.country_code AS country, p.parent_region AS region
           FROM candidates p
           WHERE p.place_id IN (
               SELECT place_id FROM message_places WHERE account_id = %s
                   AND message_id = ANY(%s::text[])
               UNION
               SELECT place_id FROM idea_places WHERE account_id = %s AND idea_id = ANY(%s::uuid[])
           ) OR (
               p.term <> ''
               AND EXISTS (SELECT 1 FROM mentioned m WHERE strpos(m.text, ' ' || p.term || ' ') > 0)
               AND NOT EXISTS (
                   SELECT 1 FROM candidates other WHERE other.term = p.term AND other.place_id <> p.place_id
               )
           )
           ORDER BY lower(p.name), p.place_id""",
        (evidence, account_id, account_id, list(message_ids), account_id, idea_ids),
    )
    places = [RecalledPlace.model_validate(row) for row in await cursor.fetchall()]

    cursor = await conn.execute(
        """SELECT mention->>'name' AS name, mention->>'country_code' AS country,
                  mention->>'parent_region' AS region
           FROM retrieval_documents d
           CROSS JOIN LATERAL jsonb_array_elements(d.metadata->'place_mentions') AS mention
           WHERE d.account_id = %s AND d.point_id = ANY(%s::text[])
           AND mention->>'name' IS NOT NULL
           ORDER BY d.point_id""",
        (account_id, [f"message:{message_id}" for message_id in message_ids]),
    )
    extracted = [RecalledPlace.model_validate(row) for row in await cursor.fetchall()]
    for mention in (*extracted, *idea_locations):
        if not any(
            place.name.casefold() == mention.name.casefold()
            and _compatible_qualifier(place.country, mention.country)
            and _compatible_qualifier(place.region, mention.region)
            for place in places
        ):
            places.append(mention)
    return places


def _compatible_qualifier(first: str | None, second: str | None) -> bool:
    if not first or not second:
        return True
    # An idea's human-readable country need not use the same form as a saved ISO code.
    if (len(first) == 2) != (len(second) == 2):
        return True
    return first.casefold() == second.casefold()
