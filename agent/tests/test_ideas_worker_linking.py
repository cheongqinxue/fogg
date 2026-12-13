"""Exercise durable idea enrichment and transactional place publication."""

from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from backend.database import get_pool
from backend.ideas import IdeaCapture, IdeaEnrichment, get_idea, save_capture
from backend.ideas.checks import CheckResult
from backend.ideas.worker import IdeasWorker
from backend.places import PlaceCandidate, save_place

pytestmark = pytest.mark.integration


def _capture() -> IdeaCapture:
    return IdeaCapture(
        capture_id=uuid4(),
        kind="image",
        source_url="https://www.gltjp.com/en/article/item/20174/",
        media_url="https://media.example.test/zenkoji.jpg",
        page_url="https://www.gltjp.com/en/article/item/20174/",
        page_title="Zenkōji Temple",
        metadata={"alt": "Zenkōji Temple in Nagano"},
        page_context_html="<article>Zenkōji Temple in Nagano, Japan</article>",
    )


def _candidate() -> PlaceCandidate:
    from backend.places import Point

    return PlaceCandidate(
        name="Zenkōji Temple",
        country_code="JP",
        parent_region="Nagano",
        kind="place_of_worship",
        provider="nominatim_public",
        provider_place_id="way:10001",
        point=Point(coordinates=(138.1877, 36.6616)),
    )


async def _published_idea(*, monkeypatch, resolver=None):
    from backend.ideas import worker as ideas_worker

    monkeypatch.setattr(
        ideas_worker,
        "check_capture",
        AsyncMock(
            return_value=CheckResult(
                "Zenkōji Temple, Nagano, Japan", {"page_context_available": True}
            )
        ),
    )
    caption = IdeaEnrichment(
        caption="Zenkōji Temple in Nagano",
        location_name="Zenkōji Temple",
        location_country_code="JP",
        location_region="Nagano",
        location_kind="temple",
    )
    enrich = AsyncMock(return_value=caption)
    monkeypatch.setattr(ideas_worker, "enrich_capture", enrich)
    if resolver is not None:
        monkeypatch.setattr(ideas_worker, "_resolve_idea_place", resolver)
    idea, created = await save_capture(_capture())
    assert created
    return idea, enrich


async def test_idea_link_publishes_nominatim_place_and_recovers_resolution_retry(
    isolated_storage_account, monkeypatch
) -> None:
    from backend.etl import RetryStage
    from backend.places import PlaceResolution

    calls = 0

    async def resolve(_mention):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RetryStage("temporary lookup outage")
        return PlaceResolution(candidates=(_candidate(),))

    idea, enrich = await _published_idea(monkeypatch=monkeypatch, resolver=resolve)
    worker = IdeasWorker()
    assert await worker.process_one()  # check capture
    assert await worker.process_one()  # extract caption and place mention
    async with get_pool().connection() as conn:
        cursor = await conn.execute(
            """SELECT count(*) AS total FROM agent_chat_messages
               WHERE account_id = %s
                 AND message #>> '{data,additional_kwargs,lc_source}' = 'idea_ingestion'
                 AND message #>> '{data,additional_kwargs,lc_data,idea_id}' = %s""",
            (isolated_storage_account, str(idea.idea_id)),
        )
        assert (await cursor.fetchone())["total"] == 1
    assert await worker.process_one()  # transient place resolution failure
    async with get_pool().connection() as conn:
        await conn.execute("UPDATE pgmq.q_ideas_ingestion SET vt = now()")
    assert await worker.process_one()  # retry only place resolution
    assert await worker.process_one()  # publish place, link, and ready state atomically
    assert not await worker.process_one()
    enrich.assert_awaited_once()
    persisted = await get_idea(idea.idea_id)
    assert persisted is not None
    assert persisted.enrichment_result.location_resolution == "linked"

    async with get_pool().connection() as conn:
        cursor = await conn.execute(
            """SELECT status, enrichment_result->>'location_resolution' AS resolution,
                      failure_reason FROM ideas WHERE account_id = %s AND idea_id = %s""",
            (isolated_storage_account, idea.idea_id),
        )
        assert await cursor.fetchone() == {
            "status": "ready",
            "resolution": "linked",
            "failure_reason": None,
        }
        cursor = await conn.execute(
            """SELECT p.place_id, p.name, p.country_code, p.parent_region, p.provider,
                      p.provider_place_id, ST_X(p.point_geometry) AS longitude,
                      ST_Y(p.point_geometry) AS latitude
               FROM idea_places ip JOIN places p USING (account_id, place_id)
               WHERE ip.account_id = %s AND ip.idea_id = %s""",
            (isolated_storage_account, idea.idea_id),
        )
        place = await cursor.fetchone()
        assert persisted.enrichment_result.location_place_id == place["place_id"]
        assert place == {
            "place_id": persisted.enrichment_result.location_place_id,
            "name": "Zenkōji Temple",
            "country_code": "JP",
            "parent_region": "Nagano",
            "provider": "nominatim_public",
            "provider_place_id": "way:10001",
            "longitude": 138.1877,
            "latitude": 36.6616,
        }
        cursor = await conn.execute(
            """SELECT count(*) AS total FROM agent_chat_messages
               WHERE account_id = %s
                 AND message #>> '{data,additional_kwargs,lc_source}' = 'idea_ingestion'""",
            (isolated_storage_account,),
        )
        assert (await cursor.fetchone())["total"] == 1


async def test_idea_link_reuses_qualified_saved_place_and_no_match_still_publishes(
    isolated_storage_account, monkeypatch
) -> None:
    from backend.ideas import worker as ideas_worker
    from backend.places import PlaceResolution

    saved = await save_place(_candidate())
    judge = AsyncMock(return_value=ideas_worker._PlaceChoice(candidate_id="c0"))
    model = Mock()
    model.with_structured_output.return_value.ainvoke = judge
    monkeypatch.setattr(ideas_worker, "create_chat_model", lambda **_: model)
    monkeypatch.setattr(
        ideas_worker,
        "get_settings",
        lambda: type(
            "Settings",
            (),
            {
                "ideas_public_nominatim_enabled": False,
                "nominatim_public_user_agent": "",
                "messages_private_nominatim_enabled": False,
            },
        )(),
    )
    idea, _ = await _published_idea(monkeypatch=monkeypatch)
    worker = IdeasWorker()
    for _ in range(4):
        assert await worker.process_one()
    assert not await worker.process_one()
    persisted = await get_idea(idea.idea_id)
    assert persisted is not None
    assert persisted.enrichment_result.location_place_id == saved.place_id

    async with get_pool().connection() as conn:
        cursor = await conn.execute(
            """SELECT count(*) AS total FROM idea_places
               WHERE account_id = %s AND idea_id = %s AND place_id = %s""",
            (isolated_storage_account, idea.idea_id, saved.place_id),
        )
        assert (await cursor.fetchone())["total"] == 1

    no_match = AsyncMock(return_value=PlaceResolution())
    next_idea, _ = await _published_idea(monkeypatch=monkeypatch, resolver=no_match)
    for _ in range(4):
        assert await worker.process_one()
    assert not await worker.process_one()
    persisted = await get_idea(next_idea.idea_id)
    assert persisted is not None
    assert persisted.enrichment_result.location_place_id is None
    async with get_pool().connection() as conn:
        cursor = await conn.execute(
            """SELECT status, enrichment_result->>'location_resolution' AS resolution
               FROM ideas WHERE account_id = %s AND idea_id = %s""",
            (isolated_storage_account, next_idea.idea_id),
        )
        assert await cursor.fetchone() == {"status": "ready", "resolution": "not_found"}
        cursor = await conn.execute(
            "SELECT count(*) AS total FROM idea_places WHERE account_id = %s AND idea_id = %s",
            (isolated_storage_account, next_idea.idea_id),
        )
        assert (await cursor.fetchone())["total"] == 0
