"""Authorization stays private and is enforced when retrieval reaches storage."""

import asyncio
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from backend.memory.retrieval import RetrievalPoint, TextPoint
from backend.memory.retrieval._postgres import upsert_document
from pydantic import ValidationError
from utils.authorization import RequestCredentials, authorized_account_id, request_credentials


async def test_storage_derives_account_from_credentials(monkeypatch):
    account = uuid4()
    verifier = AsyncMock(return_value=str(account))
    monkeypatch.setattr("utils.identity.verify_identity_token", verifier)
    conn = AsyncMock()
    point = TextPoint(point_id="idea:1", text="Nagano")
    token = request_credentials.set(RequestCredentials("Bearer secret"))
    try:
        await upsert_document(conn, point)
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
            await upsert_document(conn, TextPoint(point_id="x", text="Nagano"))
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
    from backend.ideas import list_ideas
    from backend.itineraries import list_saved_itineraries
    from backend.messages import list_messages
    from backend.profiles import get_profile
    from layout import get_user_layout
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
    from backend.ideas import IdeaCapture, create_idea, get_idea, list_ideas
    from backend.itineraries import list_saved_itineraries
    from backend.messages import append_message, delete_user_messages, list_messages
    from backend.profiles import BioDetails, get_profile, save_bio_details
    from langchain_core.messages import HumanMessage
    from layout import delete_user_layout, get_or_create_user_layout, get_user_layout
    from utils.settings import reset_settings_for_tests
    from utils.user_tool_config import (
        get_provider_credential,
        get_tool_active_overrides,
        save_provider_credential,
        set_tool_active,
    )

    monkeypatch.setenv("KMS_BACKEND", "local")
    monkeypatch.setenv("KMS_LOCAL_ENCRYPTION_KEY", b64encode(bytes(range(32))).decode())
    reset_settings_for_tests()
    first = isolated_storage_account
    await save_bio_details(BioDetails(name="First"))
    idea, _ = await create_idea(
        IdeaCapture(
            capture_id=uuid4(),
            kind="link",
            source_url="https://example.test/first-idea",
            page_title="First idea",
        )
    )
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
    assert await get_idea(idea.idea_id) is None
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
    assert (await list_messages())[0][-1].message.content == "First message"
    assert await get_user_layout() is not None
