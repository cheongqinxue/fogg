"""Shared pytest hooks for the ``agent/tests/`` suite."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator

import pytest
from utils.request_context import request_account_id
from utils.settings import reset_settings_for_tests


@pytest.fixture(autouse=True)
def clear_cached_settings(monkeypatch) -> Iterator[None]:
    """Isolate environment-backed configuration between tests."""
    monkeypatch.setenv("GEOLM_ENABLED", "false")
    reset_settings_for_tests()
    yield
    reset_settings_for_tests()


@pytest.fixture
def account_context(monkeypatch) -> Iterator[str]:
    """Supply an explicit account for tests that call tools without HTTP."""
    account_id = "test-account"
    from unittest.mock import AsyncMock

    from utils.authorization import RequestCredentials, request_credentials

    credential_token = request_credentials.set(RequestCredentials("Bearer unit-test-session"))
    monkeypatch.setattr(
        "utils.identity.verify_identity_token",
        AsyncMock(return_value="00000000-0000-4000-8000-000000000001"),
    )
    token = request_account_id.set(account_id)
    try:
        yield account_id
    finally:
        request_account_id.reset(token)
        request_credentials.reset(credential_token)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Mark collected tests as ``unit`` unless they opt into another tier."""
    other_tiers = frozenset({"integration", "benchmark", "simulated_google", "model_eval"})
    for item in items:
        if other_tiers.intersection(item.keywords):
            continue
        if "unit" not in item.keywords:
            item.add_marker(pytest.mark.unit)


@pytest.fixture
async def authenticated_storage_session():
    """Bind real database sessions for integration tests, restoring context after the test."""
    from uuid import UUID

    from backend.accounts import _issue_session
    from backend.database import get_pool
    from utils.authorization import RequestCredentials, request_credentials

    initial = request_credentials.set(None)

    async def bind(account_id):
        async with get_pool().connection() as conn:
            session = await _issue_session(conn, UUID(str(account_id)))
        request_credentials.set(RequestCredentials(f"Bearer {session.access_token}"))
        return session

    try:
        yield bind
    finally:
        request_credentials.reset(initial)


@pytest.fixture
async def isolated_database_url() -> AsyncIterator[str]:
    import os
    from uuid import uuid4

    from psycopg import AsyncConnection, sql
    from psycopg.conninfo import make_conninfo

    url = os.environ.get("FOGG_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("FOGG_TEST_POSTGRES_URL not set")
    database_name = f"fogg_test_{uuid4().hex}"
    database = sql.Identifier(database_name)
    async with await AsyncConnection.connect(url, autocommit=True) as conn:
        await conn.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(database))
        try:
            yield make_conninfo(url, dbname=database_name)
        finally:
            await conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(database))


@pytest.fixture
async def isolated_storage_account(
    isolated_database_url, monkeypatch, authenticated_storage_session
):
    from backend.database import get_pool, init_database, shutdown_database
    from utils.settings import reset_settings_for_tests

    monkeypatch.setenv("AGENT_DATABASE_URL", isolated_database_url)
    monkeypatch.setenv("FOGG_ENV", "test")
    monkeypatch.setenv("IDENTITY_BACKEND", "password")
    reset_settings_for_tests()
    await init_database()
    try:
        async with get_pool().connection() as conn:
            cursor = await conn.execute("INSERT INTO users DEFAULT VALUES RETURNING account_id")
            account_id = str((await cursor.fetchone())["account_id"])
        await authenticated_storage_session(account_id)
        yield account_id
    finally:
        await shutdown_database()
