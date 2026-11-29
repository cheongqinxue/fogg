"""Extension chat uses the regular streaming path with extension-token auth."""

from __future__ import annotations

from uuid import UUID

import pytest
from api.app import app
from api.auth import authenticated_account_id, authenticated_extension_account_id
from api.messages.history import MessageHistoryResponse
from api.routes import extension_chat
from api.routes.chat_handlers import ChatRequest, stream_chat_events
from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from httpx import ASGITransport, AsyncClient


@pytest.mark.asyncio
async def test_extension_history_uses_verified_account_and_cursor(monkeypatch) -> None:
    async def lookup(token: str) -> str | None:
        return "verified-account" if token == "extension-token" else None

    async def list_messages(cursor: str | None) -> MessageHistoryResponse:
        from utils.authorization import require_credentials

        assert require_credentials().authorization == "Bearer extension-token"
        assert cursor == "older-page"
        return MessageHistoryResponse(messages=[], has_more=False, next_cursor=None)

    monkeypatch.setattr("api.auth.get_extension_access_account_id", lookup)
    monkeypatch.setattr(extension_chat, "list_ui_messages", list_messages)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        path = "/v1/extension/chat/messages?cursor=older-page&account_id=other-account"
        result = await client.get(path, headers={"Authorization": "Bearer extension-token"})
        assert result.status_code == 200
        assert result.json() == {"messages": [], "has_more": False, "next_cursor": None}
        denied = await client.get(path, headers={"Cookie": "fogg_session=web-session"})
        assert denied.status_code == 401


@pytest.mark.asyncio
async def test_chat_stream_opens_before_starting_the_agent(monkeypatch) -> None:
    def unexpected_graph():
        pytest.fail("The stream should open before loading the graph")

    monkeypatch.setattr("api.routes.chat_handlers.get_graph", unexpected_graph)
    events = stream_chat_events(ChatRequest(message="Hello"))
    try:
        assert await anext(events) == ": connected\n\n"
    finally:
        await events.aclose()


@pytest.mark.asyncio
async def test_extension_chat_stream_uses_verified_extension_account(monkeypatch) -> None:
    calls: list[tuple[str, object]] = []

    def fake_stream(request):
        calls.append(request)
        return StreamingResponse(
            iter(['data: {"type":"assistant_delta","delta":"Hello"}\n\n']),
            media_type="text/event-stream",
        )

    monkeypatch.setattr(extension_chat, "chat_stream_response", fake_stream)
    app.dependency_overrides[authenticated_extension_account_id] = lambda: (
        "verified-extension-account"
    )
    app.dependency_overrides[authenticated_account_id] = lambda: "wrong-web-account"
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(
                "/v1/extension/chat/stream",
                headers={"Authorization": "Bearer extension-token"},
                json={"message": "Plan a weekend in Nagano"},
            )

        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.text == 'data: {"type":"assistant_delta","delta":"Hello"}\n\n'
        assert len(calls) == 1
        request = calls[0]
        assert request.message == "Plan a weekend in Nagano"
    finally:
        app.dependency_overrides.pop(authenticated_extension_account_id, None)
        app.dependency_overrides.pop(authenticated_account_id, None)


@pytest.mark.asyncio
async def test_extension_chat_stream_does_not_accept_web_session_auth() -> None:
    async def reject_extension_token():
        raise HTTPException(status_code=401, detail="Extension access token required")

    app.dependency_overrides[authenticated_extension_account_id] = reject_extension_token
    app.dependency_overrides[authenticated_account_id] = lambda: "web-account"
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(
                "/v1/extension/chat/stream",
                json={"message": "Hello"},
            )

        assert response.status_code == 401
    finally:
        app.dependency_overrides.pop(authenticated_extension_account_id, None)
        app.dependency_overrides.pop(authenticated_account_id, None)


@pytest.mark.asyncio
async def test_extension_chat_activity_extends_the_shared_idle_session(monkeypatch) -> None:
    from backend import extension_auth
    from backend.accounts import SESSION_IDLE_TIMEOUT, _token_hash

    calls: list[tuple[str, tuple[object, ...]]] = []

    class Cursor:
        async def fetchone(self):
            return {"account_id": UUID("b33b8f4c-8573-4323-a822-3b604edfc7f0")}

    class Connection:
        async def execute(self, query, params):
            calls.append((query, params))
            return Cursor()

    class ConnectionContext:
        async def __aenter__(self):
            return Connection()

        async def __aexit__(self, *_args):
            return None

    class Pool:
        def connection(self):
            return ConnectionContext()

    monkeypatch.setattr(extension_auth, "get_pool", lambda: Pool())
    account_id = await extension_auth.get_extension_access_account_id("valid-token")

    assert account_id == "b33b8f4c-8573-4323-a822-3b604edfc7f0"
    query, params = calls[0]
    assert "UPDATE user_sessions" in query
    assert "access_expires_at > clock_timestamp()" in query
    assert params == (SESSION_IDLE_TIMEOUT, _token_hash("valid-token"))
