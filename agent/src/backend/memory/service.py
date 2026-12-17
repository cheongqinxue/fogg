"""Authorized memory lookup and JSON-safe recall serialization."""

import asyncio
from collections import deque
from collections.abc import Sequence
from uuid import UUID

import httpx
from langchain_core.messages import BaseMessage, HumanMessage
from master.state import AgentState
from psycopg import OperationalError
from utils.authorization import authorized_account_id
from utils.settings import get_settings

from backend.database import get_pool
from backend.memory._models import MemoryRecall, RecallNotificationData, RecallUpdate
from backend.memory.protocol import MemoryUnavailable
from backend.memory.retrieval import (
    RetrievalQuery,
    RetrievalScope,
    SearchHit,
    create_retrieval,
    fuse_rankings,
)
from backend.memory.retrieval.geo import GeoQuery, PostgresGeoIndex
from backend.memory.store import (
    indexed_itinerary_points,
    read_ideas,
    read_itineraries,
    read_message_place_links,
    read_places,
    read_snippets,
)
from backend.messages.text import searchable_text
from backend.places import (
    GeocoderProtocol,
    GeocoderUnavailable,
    LocalNominatimGeocoder,
    Place,
    PlaceCandidate,
    PlaceLinkContext,
    PlaceMention,
    PublicNominatimGeocoder,
    country_code_for_name,
    country_codes_in_text,
    find_saved_places_in_area,
    recognize_toponyms,
    resolve_place,
)


async def _search(latest: BaseMessage, state: AgentState) -> RecallUpdate | None:
    text = latest.text.strip()
    seen_messages: set[str] = set()
    seen_ideas: set[UUID] = set()
    seen_itineraries: set[UUID] = set()
    seen_places: set[UUID | tuple[str, str, str]] = set()
    source_ids: list[str] = []
    previous_texts: deque[str] = deque(maxlen=2)
    link_context = PlaceLinkContext(current=text)
    for message in state["messages"]:
        if message is latest:
            link_context = PlaceLinkContext(current=text, previous=tuple(reversed(previous_texts)))
        elif prior_text := searchable_text(message):
            previous_texts.append(prior_text)
        if message.additional_kwargs.get("lc_source") == "memory_recall":
            previous = RecallNotificationData.model_validate(message.additional_kwargs["lc_data"])
            seen_ideas.update(idea.idea_id for idea in previous.recall.ideas)
            seen_itineraries.update(
                item.itinerary_version_id for item in previous.recall.itineraries
            )
            seen_places.update(place.recall_key for place in previous.recall.places)
            for snippet in previous.recall.messages:
                for turn in (snippet.before, snippet.hit, snippet.after):
                    if turn is not None:
                        seen_messages.update(
                            mid for mid in (turn.user_message_id, turn.assistant_message_id) if mid
                        )
        elif message.id is not None and message.id != latest.id and message.type in {"human", "ai"}:
            source_ids.append(message.id)
    checked = {tuple(link) for link in state.get("checked_recall_place_links", [])}
    geo_deadline = asyncio.get_running_loop().time() + 2.5
    toponyms = await recognize_toponyms(text)
    place_names: dict[str, str] = {}
    for toponym in toponyms:
        place_names.setdefault(toponym.name.casefold(), toponym.name)
    geo_places: list[Place] = []
    geo_targets: list[Place | PlaceCandidate] = []
    country_codes = list(country_codes_in_text(text))
    settings = get_settings()
    providers: list[GeocoderProtocol] = []
    if settings.nominatim_local_base_url.strip():
        providers.append(LocalNominatimGeocoder())
    if settings.memory_public_nominatim_enabled and settings.nominatim_public_user_agent.strip():
        providers.append(PublicNominatimGeocoder())
    for name in place_names.values():
        if asyncio.get_running_loop().time() >= geo_deadline:
            break
        country_code = country_code_for_name(name)
        if country_code:
            country_codes.append(country_code)
            continue
        mention = PlaceMention(name=name)
        try:
            async with asyncio.timeout_at(geo_deadline):
                resolution = await resolve_place(
                    mention,
                    providers=providers,
                    context=link_context,
                )
                match = resolution.match
                if match is None:
                    continue
                geo_targets.append(match)
                if isinstance(match, Place):
                    geo_places.append(match)
                    area = match.boundary_geometry
                else:
                    area = match.boundary
                if area is not None:
                    geo_places.extend(await find_saved_places_in_area(area=area))
        except (GeocoderUnavailable, TimeoutError):
            continue
    async with get_pool().connection() as conn:
        account_id = await authorized_account_id(connection=conn)
        new_links = [
            (message_id, place_id)
            for message_id, place_id in await read_message_place_links(conn, source_ids)
            if (message_id, str(place_id)) not in checked
        ]
        linked_targets = list(dict.fromkeys(place_id for _, place_id in new_links))
        excluded_messages = seen_messages | {message_id for message_id, _ in new_links}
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
        itinerary_points = await indexed_itinerary_points(conn, seen_itineraries)
    hit_ids: list[str] = []
    itinerary_ids: list[UUID] = []
    if has_message_index or itinerary_points:
        geo = PostgresGeoIndex()
        queries = [GeoQuery(place_id=place_id) for place_id in linked_targets]
        queries.extend(
            GeoQuery(place_id=place.place_id, area=place.boundary_geometry) for place in places
        )
        queries.extend(GeoQuery(country_code=code) for code in dict.fromkeys(country_codes))
        queries.extend(
            GeoQuery(place_id=target.place_id, area=target.boundary_geometry)
            for target in geo_targets
            if isinstance(target, Place)
        )
        queries.extend(
            GeoQuery(area=target.boundary)
            for target in geo_targets
            if isinstance(target, PlaceCandidate) and target.boundary is not None
        )
        geo_slots = asyncio.Semaphore(4)
        excluded = sorted(excluded_messages)
        unique_queries = list(dict.fromkeys(queries))
        retrieval = create_retrieval()

        async def search_geo(query: GeoQuery, *, itineraries: bool) -> Sequence[SearchHit]:
            async with geo_slots:
                if itineraries:
                    return await geo.search_itineraries(
                        query, limit=10, exclude_versions=tuple(seen_itineraries)
                    )
                return await geo.search(query, limit=10, exclude_message_ids=excluded)

        async def search_messages() -> list[str]:
            if not has_message_index:
                return []
            text_hits, *geo_hits = await asyncio.gather(
                retrieval.search(
                    RetrievalQuery(
                        content={"text": text}, scope=RetrievalScope(point_prefix="message:")
                    ),
                    limit=40,
                ),
                *(search_geo(query, itineraries=False) for query in unique_queries),
            )
            text_hits = [
                hit
                for hit in text_hits
                if hit.point_id.removeprefix("message:") not in excluded_messages
            ]
            return [
                hit.point_id.removeprefix("message:")
                for hit in fuse_rankings(text_hits, *geo_hits, limit=40)
                if hit.point_id.startswith("message:")
            ]

        async def search_itineraries() -> list[UUID]:
            if not itinerary_points:
                return []
            text_hits, *geo_hits = await asyncio.gather(
                retrieval.search(
                    RetrievalQuery(
                        content={"text": text}, scope=RetrievalScope(point_ids=itinerary_points)
                    ),
                    limit=10,
                ),
                *(search_geo(query, itineraries=True) for query in unique_queries),
            )
            return [
                UUID(hit.point_id.removeprefix("itinerary:"))
                for hit in fuse_rankings(text_hits, *geo_hits, limit=10)
            ]

        hit_ids, itinerary_ids = await asyncio.gather(search_messages(), search_itineraries())

    async with get_pool().connection() as conn:
        snippets, message_ids, evidence = await read_snippets(
            conn, hit_ids, latest.id, excluded_messages
        )
        linked_place_ids = list(
            dict.fromkeys([*linked_targets, *(p.place_id for p in (*places, *geo_places))])
        )
        ideas, idea_locations = await read_ideas(
            conn, text, linked_place_ids, list(dict.fromkeys(country_codes)), seen_ideas
        )
        itineraries = await read_itineraries(conn, text, seen_itineraries, itinerary_ids)
        evidence.extend(field for idea in ideas for field in (idea.title, idea.caption) if field)
        evidence.extend(place.name for place in idea_locations)
        recalled_places = await read_places(
            conn, message_ids, [idea.idea_id for idea in ideas], evidence, idea_locations
        )
    fresh_places = [place for place in recalled_places if place.recall_key not in seen_places]
    memory = (
        MemoryRecall(messages=snippets, ideas=ideas, places=fresh_places, itineraries=itineraries)
        if snippets or ideas or fresh_places or itineraries
        else None
    )
    if memory is None and not new_links:
        return None
    return RecallUpdate(
        memory=memory,
        checked_place_links=tuple(
            (message_id, str(place_id)) for message_id, place_id in new_links
        ),
    )


async def recall(state: AgentState) -> RecallUpdate | None:
    """Return account-scoped new evidence and checked-link progress for the current turn."""
    await authorized_account_id()
    latest = next(
        (
            message
            for message in reversed(state["messages"])
            if isinstance(message, HumanMessage) and not message.additional_kwargs.get("lc_source")
        ),
        None,
    )
    if latest is None or not latest.text.strip():
        return None
    try:
        async with asyncio.timeout(5):
            return await _search(latest, state)
    except (TimeoutError, OperationalError, httpx.HTTPError) as exc:
        raise MemoryUnavailable("Memory search dependency unavailable") from exc
