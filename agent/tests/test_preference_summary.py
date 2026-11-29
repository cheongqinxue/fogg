"""Preference summary writes enforce account ownership and preserve trip context."""

from uuid import uuid4

import pytest
from backend import save_preference_summary
from backend.database import get_pool
from backend.profiles import get_profile
from utils.authorization import request_credentials


async def test_preference_summary_requires_credentials():
    token = request_credentials.set(None)
    try:
        with pytest.raises(PermissionError):
            await save_preference_summary("Prefers rail")
    finally:
        request_credentials.reset(token)


@pytest.mark.parametrize("summary", ["", " \n\t "])
async def test_preference_summary_rejects_blank_text(summary, account_context, monkeypatch):
    def unexpected_pool():
        pytest.fail("Blank summaries must not reach storage")

    monkeypatch.setattr("backend.profiles.get_pool", unexpected_pool)
    with pytest.raises(ValueError, match="must not be empty"):
        await save_preference_summary(summary)


@pytest.mark.integration
async def test_preference_summary_upserts_and_preserves_other_accounts_and_trip_summary(
    isolated_storage_account,
    authenticated_storage_session,
):
    first = isolated_storage_account
    assert (await get_profile()).preference_summary is None
    assert await save_preference_summary("  Prefers rail\nAvoids crowds  ")
    assert (await get_profile()).preference_summary == "Prefers rail\nAvoids crowds"

    async with get_pool().connection() as conn:
        await conn.execute(
            """UPDATE user_summaries SET trip_summary = 'Visited Nagano',
               updated_at = '2000-01-01' WHERE account_id = %s""",
            (first,),
        )
    assert await save_preference_summary("Prefers quiet mountain towns")
    profile = await get_profile()
    assert profile.preference_summary == "Prefers quiet mountain towns"
    assert profile.trip_summary == "Visited Nagano"
    async with get_pool().connection() as conn:
        cursor = await conn.execute(
            "SELECT updated_at FROM user_summaries WHERE account_id = %s",
            (first,),
        )
        assert (await cursor.fetchone())["updated_at"].year > 2000
        second = uuid4()
        await conn.execute("INSERT INTO users(account_id) VALUES (%s)", (second,))

    await authenticated_storage_session(second)
    assert (await get_profile()).preference_summary is None
    assert await save_preference_summary("Prefers city breaks")
    assert (await get_profile()).preference_summary == "Prefers city breaks"
    await authenticated_storage_session(first)
    assert (await get_profile()).preference_summary == "Prefers quiet mountain towns"
