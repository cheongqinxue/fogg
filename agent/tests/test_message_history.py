"""GET /v1/users/{account_id}/messages."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from api.app import app
from backend.messages import AgentChatMessage
from httpx import ASGITransport, AsyncClient
from langchain_core.messages import AIMessage, HumanMessage


@pytest.fixture
async def api_client(isolated_storage_account) -> AsyncClient:
    from uuid import UUID

    from backend.accounts import _issue_session
    from backend.database import get_pool

    async with get_pool().connection() as conn:
        session = await _issue_session(conn, UUID(isolated_storage_account))
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
        headers={"Authorization": f"Bearer {session.access_token}"},
    ) as client:
        yield client


@pytest.fixture
def account_id(isolated_storage_account):
    return isolated_storage_account


class TestMessageHistory:
    @pytest.mark.unit
    @pytest.mark.asyncio
    async def test_history_returns_newest_page_in_display_order(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from api.messages import history
        from backend.messages import encode_cursor

        timestamp = datetime(2026, 11, 15, 3, 20, tzinfo=UTC)
        rows = [
            AgentChatMessage(
                id=8,
                message=HumanMessage("Earlier"),
                created_at=timestamp,
            ),
            AgentChatMessage(
                id=9,
                message=AIMessage("Later"),
                created_at=timestamp,
            ),
        ]

        async def fake_list_messages(before_id: int | None = None):
            assert before_id is None
            return rows, True

        monkeypatch.setattr(history, "list_messages", fake_list_messages)
        response = await history.list_ui_messages()

        assert [message.id for message in response.messages] == ["8", "9"]
        assert [message.text for message in response.messages] == ["Earlier", "Later"]
        assert response.messages[0].timestamp == timestamp
        assert response.has_more is True
        assert response.next_cursor == encode_cursor(8)

    @pytest.mark.unit
    @pytest.mark.asyncio
    async def test_history_cursor_fetches_strictly_older_page(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from api.messages import history
        from backend.messages import encode_cursor

        received: list[int | None] = []

        async def fake_list_messages(before_id: int | None = None):
            received.append(before_id)
            return [], False

        monkeypatch.setattr(history, "list_messages", fake_list_messages)
        result = await history.list_ui_messages(encode_cursor(50))

        assert received == [50]
        assert result.messages == []
        assert result.has_more is False
        assert result.next_cursor is None

    @pytest.mark.unit
    @pytest.mark.asyncio
    async def test_history_rejects_invalid_cursor_without_store_access(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from api.messages import history

        async def should_not_load(*_args, **_kwargs):
            raise AssertionError("store should not be queried for invalid cursor")

        monkeypatch.setattr(history, "list_messages", should_not_load)
        with pytest.raises(ValueError, match="Invalid message cursor"):
            await history.list_ui_messages("not-a-cursor")

    @pytest.mark.unit
    def test_legacy_backfill_uses_checkpoint_order_and_times(self) -> None:
        from backend.messages.store import _legacy_rows
        from langchain_core.messages import AIMessage, HumanMessage

        old = SimpleNamespace(
            checkpoint={
                "ts": "2026-11-15T01:00:00+00:00",
                "channel_values": {
                    "messages": [HumanMessage(content="First"), AIMessage(content="Reply 1")]
                },
            },
        )
        new = SimpleNamespace(
            checkpoint={
                "ts": "2026-11-15T02:00:00+00:00",
                "channel_values": {
                    "messages": [
                        HumanMessage(content="First"),
                        AIMessage(content="Reply 1"),
                        HumanMessage(content="Second"),
                        AIMessage(content="Reply 2"),
                    ],
                },
            },
        )

        assert [
            (message.type, message.content, timestamp)
            for message, timestamp in _legacy_rows([new, old])
        ] == [
            ("human", "First", datetime(2026, 11, 15, 1, 0, tzinfo=UTC)),
            ("ai", "Reply 1", datetime(2026, 11, 15, 1, 0, tzinfo=UTC)),
            ("human", "Second", datetime(2026, 11, 15, 2, 0, tzinfo=UTC)),
            ("ai", "Reply 2", datetime(2026, 11, 15, 2, 0, tzinfo=UTC)),
        ]

    @pytest.mark.integration
    @pytest.mark.asyncio
    async def test_list_ui_messages_empty_thread(
        self, api_client: AsyncClient, account_id: str
    ) -> None:
        response = await api_client.get(f"/v1/users/{account_id}/messages")
        assert response.status_code == 200
        assert response.json() == {"messages": [], "has_more": False, "next_cursor": None}

    @pytest.mark.integration
    @pytest.mark.asyncio
    async def test_get_messages_http(self, api_client: AsyncClient, account_id: str) -> None:
        """HTTP route returns independently stored transcript rows with stable metadata."""
        from backend.messages import append_message

        await append_message(HumanMessage("User says one"))
        await append_message(AIMessage("Agent says one"))
        response = await api_client.get(f"/v1/users/{account_id}/messages")
        assert response.status_code == 200
        body = response.json()
        assert body["has_more"] is False
        assert body["next_cursor"] is None
        assert [message["role"] for message in body["messages"]] == ["user", "assistant"]
        assert [message["text"] for message in body["messages"]] == [
            "User says one",
            "Agent says one",
        ]
        assert all(message["id"] for message in body["messages"])
        timestamps = [datetime.fromisoformat(message["timestamp"]) for message in body["messages"]]
        assert all(timestamp.utcoffset() == timedelta(0) for timestamp in timestamps)
