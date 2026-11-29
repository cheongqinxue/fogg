"""Authorization stays private and is enforced when retrieval reaches storage."""

import asyncio
from uuid import uuid4
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from backend.retrieval import RetrievalPoint
from backend.retrieval._postgres import upsert_document
from utils.authorization import RequestCredentials, authorized_account_id, request_credentials


async def test_storage_derives_account_from_credentials(monkeypatch):
    account = uuid4()
    verifier = AsyncMock(return_value=str(account))
    monkeypatch.setattr("utils.identity.verify_identity_token", verifier)
    conn = AsyncMock()
    point = RetrievalPoint(point_id="idea:1", content={"text": "Nagano"})
    token = request_credentials.set(RequestCredentials("Bearer secret"))
    try:
        await upsert_document(conn, point, "Nagano", 1)
    finally:
        request_credentials.reset(token)
    assert conn.execute.call_args.args[1][0] == account
    verifier.assert_awaited_once_with("secret", connection=conn)
    assert "secret" not in repr(RequestCredentials("Bearer secret"))
    with pytest.raises(ValidationError):
        RetrievalPoint(point_id="x", content={}, account_id=str(account))


async def test_storage_denies_invalid_credentials_before_writing(monkeypatch):
    monkeypatch.setattr("utils.identity.verify_identity_token", AsyncMock(return_value=None))
    conn = AsyncMock()
    token = request_credentials.set(RequestCredentials("Bearer expired"))
    try:
        with pytest.raises(PermissionError):
            await upsert_document(conn, RetrievalPoint(point_id="x", content={}), "", 0)
    finally:
        request_credentials.reset(token)
    conn.execute.assert_not_called()


async def test_concurrent_requests_keep_credentials_isolated(monkeypatch):
    accounts = {"one": str(uuid4()), "two": str(uuid4())}

    async def verify(token):
        await asyncio.sleep(0)
        return accounts[token]

    monkeypatch.setattr("utils.identity.verify_identity_token", verify)

    async def access(token):
        context_token = request_credentials.set(RequestCredentials(f"Bearer {token}"))
        try:
            await asyncio.sleep(0)
            return str(await authorized_account_id())
        finally:
            request_credentials.reset(context_token)

    assert await asyncio.gather(access("one"), access("two")) == list(accounts.values())
    with pytest.raises(PermissionError):
        await authorized_account_id()


@pytest.mark.parametrize(
    "operation",
    [
        "profile",
        "ideas",
        "itineraries",
        "layout",
        "transcript",
        "credentials",
        "preferences",
    ],
)
async def test_feature_repository_rejects_missing_credentials_before_sql(operation, monkeypatch):
    from backend.profiles import get_profile
    from backend.ideas import list_ideas
    from backend.itineraries import list_saved_itineraries
    from layout import get_user_layout
    from backend.messages import list_messages
    from utils.user_tool_config import get_provider_credential, get_tool_active_overrides

    operations = {
        "profile": get_profile,
        "ideas": list_ideas,
        "itineraries": list_saved_itineraries,
        "layout": get_user_layout,
        "transcript": list_messages,
        "credentials": lambda: get_provider_credential("tavily"),
        "preferences": get_tool_active_overrides,
    }
    token = request_credentials.set(None)
    try:
        with pytest.raises(PermissionError):
            await operations[operation]()
    finally:
        request_credentials.reset(token)


@pytest.mark.integration
async def test_feature_repositories_keep_accounts_isolated(
    isolated_storage_account,
    authenticated_storage_session,
    monkeypatch,
):
    from base64 import b64encode
    from backend.database import get_pool
    from backend.profiles import BioDetails, get_profile, save_bio_details
    from backend.ideas import create_idea, list_ideas, get_idea
    from backend.itineraries import list_saved_itineraries
    from layout import get_user_layout, get_or_create_user_layout, delete_user_layout
    from backend.messages import append_message, list_messages, delete_user_messages
    from langchain_core.messages import HumanMessage
    from utils.user_tool_config import (
        save_provider_credential,
        get_provider_credential,
        set_tool_active,
        get_tool_active_overrides,
    )
    from utils.settings import reset_settings_for_tests

    monkeypatch.setenv("KMS_BACKEND", "local")
    monkeypatch.setenv("KMS_LOCAL_ENCRYPTION_KEY", b64encode(bytes(range(32))).decode())
    reset_settings_for_tests()
    first = isolated_storage_account
    await save_bio_details(BioDetails(name="First"))
    idea, _ = await create_idea(uuid4(), {"title": "First idea"})
    await get_or_create_user_layout()
    await append_message(HumanMessage("First message"))
    await save_provider_credential("tavily", "first-dummy-key")
    await set_tool_active("web_search", True)
    async with get_pool().connection() as conn:
        cursor = await conn.execute("INSERT INTO users DEFAULT VALUES RETURNING account_id")
        second = (await cursor.fetchone())["account_id"]
        cursor = await conn.execute(
            "INSERT INTO trips(account_id, name) VALUES (%s, 'First trip') RETURNING trip_id",
            (first,),
        )
        trip_id = (await cursor.fetchone())["trip_id"]
        await conn.execute(
            "INSERT INTO itinerary_versions(trip_id, version_number) VALUES (%s, 1)", (trip_id,)
        )
    assert len((await list_saved_itineraries()).trips) == 1
    await authenticated_storage_session(second)
    assert (await get_profile()).bio.name is None
    assert await get_idea(idea["idea_id"]) is None
    assert await list_ideas() == []
    assert (await list_saved_itineraries()).trips == []
    assert await get_user_layout() is None
    assert await get_provider_credential("tavily") is None
    assert await get_tool_active_overrides() == {}
    assert await list_messages() == ([], False)
    assert await delete_user_layout() == 0
    assert await delete_user_messages() == 0
    await save_bio_details(BioDetails(name="Second"))
    await save_provider_credential("tavily", "second-dummy-key")
    await authenticated_storage_session(first)
    assert (await get_profile()).bio.name == "First"
    assert await get_provider_credential("tavily") == "first-dummy-key"
    assert await get_tool_active_overrides() == {"web_search": True}
    assert (await list_messages())[0][-1]["message"]["data"]["content"] == "First message"
    assert await get_user_layout() is not None
