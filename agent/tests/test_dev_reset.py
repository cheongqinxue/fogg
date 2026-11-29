"""Dev reset endpoint."""

from __future__ import annotations


import pytest
from api.dev_reset import DevResetRequest, reset_agent_state
from api.messages.store import append_message
from backend.database import init_database, shutdown_database
from layout import get_or_create_user_layout
from utils.checkpointing import init_checkpointer, shutdown_checkpointer


class TestDevReset:
    @pytest.mark.integration
    @pytest.mark.asyncio
    async def test_reset_single_thread(
        self, isolated_storage_account, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Deleting one thread removes layout and checkpoint messages."""
        monkeypatch.setenv("AGENT_DEV_RESET_ENABLED", "true")
        monkeypatch.setenv("FOGG_ENV", "dev")
        from utils.settings import reset_settings_for_tests

        reset_settings_for_tests()
        await init_database()
        await init_checkpointer()
        account_id = isolated_storage_account
        try:
            await get_or_create_user_layout()
            await append_message("user", "hello")
            graph = __import__("master.agent", fromlist=["get_graph"]).get_graph()
            from langchain_core.messages import HumanMessage

            await graph.aupdate_state(
                {"configurable": {"thread_id": account_id}},
                {"messages": [HumanMessage(content="hello")]},
            )
            result = await reset_agent_state(DevResetRequest(account_id=account_id))
            assert result.layout_rows_removed == 1
            state = await graph.aget_state({"configurable": {"thread_id": account_id}})
            assert not state.values.get("messages")
        finally:
            await shutdown_checkpointer()
            await shutdown_database()
