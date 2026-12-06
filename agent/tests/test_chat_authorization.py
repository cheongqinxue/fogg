"""Chat orchestration selects checkpoint partitions from credentials, without account arguments."""

import asyncio
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from api.routes import chat_handlers
from utils.authorization import RequestCredentials, request_credentials
from utils.checkpointing import checkpoint_thread_id


async def test_concurrent_chat_uses_credential_account_for_checkpoint(monkeypatch):
    accounts = {"first-token": str(uuid4()), "second-token": str(uuid4())}
    seen = {}

    async def verify(token):
        await asyncio.sleep(0)
        return accounts[token]

    class FakeGraph:
        async def astream_events(self, payload, *, config, version):
            seen[payload["messages"][0].content] = config["configurable"]["thread_id"]
            await asyncio.sleep(0)
            if False:
                yield None

    monkeypatch.setattr("utils.identity.verify_identity_token", verify)
    monkeypatch.setattr("utils.checkpointing.get_pool_if_initialized", lambda: None)
    monkeypatch.setattr(chat_handlers, "get_graph", FakeGraph)
    monkeypatch.setattr(chat_handlers, "recall", AsyncMock(return_value=None))
    monkeypatch.setattr(chat_handlers, "append_messages", AsyncMock())
    monkeypatch.setattr(
        chat_handlers, "_assistant_done_payload", AsyncMock(return_value={"type": "assistant_done"})
    )

    async def chat(token):
        context_token = request_credentials.set(RequestCredentials(f"Bearer {token}"))
        try:
            request = chat_handlers.ChatRequest(message=token)
            async for _ in chat_handlers.stream_chat_events(request):
                pass
        finally:
            request_credentials.reset(context_token)

    await asyncio.gather(*(chat(token) for token in accounts))
    assert seen == accounts
    assert request_credentials.get() is None


async def test_checkpoint_selection_requires_credentials():
    token = request_credentials.set(None)
    try:
        with pytest.raises(PermissionError):
            await checkpoint_thread_id()
    finally:
        request_credentials.reset(token)
