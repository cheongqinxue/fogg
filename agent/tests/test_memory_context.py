"""Recall contracts, transient context isolation, and checkpoint/archive exclusion."""

import asyncio
import json
from unittest.mock import AsyncMock

import pytest
from api.messages.persistence import MessagePersistenceHandler
from api.routes import chat_handlers
from backend.memory import MemoryPoint, MemoryRecall, MemoryUnavailable, recall, service
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import tools_condition
from master import context
from master.nodes import build_model_node
from utils.model_context import turn_model_context

RECALL = {"points": [{"point_id": "idea:1", "text": "Wants to ski in Hakuba", "source": "idea:1"}]}


async def test_memory_serializes_facts_without_agent_wording(monkeypatch, account_context):
    engine = AsyncMock()
    engine.recall.return_value = MemoryRecall(points=(MemoryPoint(**RECALL["points"][0]),))
    monkeypatch.setattr(service, "get_memory", lambda: engine)
    assert await recall("Where should I go?") == RECALL
    engine.recall.assert_awaited_once_with("Where should I go?")
    engine.recall.return_value = None
    assert await recall("No relevant memories") is None


async def test_default_memory_has_no_indexed_points(account_context):
    assert await recall("Where should I go?") is None


async def test_memory_rejects_missing_credentials():
    from utils.authorization import request_credentials

    token = request_credentials.set(None)
    try:
        with pytest.raises(PermissionError):
            await recall("private question")
    finally:
        request_credentials.reset(token)


@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("has_recall", [False, True])
async def test_recall_is_reused_in_tool_loop_but_never_saved(monkeypatch, streaming, has_recall):
    recall_mock = AsyncMock(side_effect=[RECALL if has_recall else None, None])
    monkeypatch.setattr(context, "recall", recall_mock)
    monkeypatch.setattr("master.nodes.get_active_tools", AsyncMock(return_value=[]))
    archived = []

    async def persist(messages):
        archived.extend(messages)

    monkeypatch.setattr(chat_handlers, "append_messages", persist)
    monkeypatch.setattr("api.messages.persistence.append_messages", persist)
    monkeypatch.setattr(
        chat_handlers, "_assistant_done_payload", AsyncMock(return_value={"type": "assistant_done"})
    )
    received = []
    responses = iter(
        [
            AIMessage("", tool_calls=[{"name": "probe", "args": {}, "id": "call-1"}]),
            AIMessage("Try Hakuba"),
            AIMessage("Next turn"),
        ]
    )

    class Model:
        async def ainvoke(self, messages):
            received.append(list(messages))
            return next(responses)

    async def tools(state):
        return {"messages": [ToolMessage("Found a resort", tool_call_id="call-1")]}

    builder = StateGraph(MessagesState)
    builder.add_node(
        "agent", build_model_node(Model(), system_prompt="System", token_counter=len, tools=[])
    )
    builder.add_node("tools", tools)
    builder.add_edge(START, "agent")
    builder.add_conditional_edges("agent", tools_condition, {"tools": "tools", END: END})
    builder.add_edge("tools", "agent")
    graph = builder.compile(checkpointer=MemorySaver())
    monkeypatch.setattr(chat_handlers, "get_graph", lambda: graph)
    config = {"configurable": {"thread_id": "test"}, "callbacks": [MessagePersistenceHandler()]}
    monkeypatch.setattr(chat_handlers, "_langgraph_config", AsyncMock(return_value=config))

    request = chat_handlers.ChatRequest(message="Recommend skiing")
    if streaming:
        frames = [frame async for frame in chat_handlers.stream_chat_events(request)]
        events = [json.loads(frame[6:]) for frame in frames if frame.startswith("data: ")]
        recalls = [event for event in events if event["type"] == "memory_recall"]
        assert len(recalls) == int(has_recall)
        if has_recall:
            assert recalls[0]["message"]["data"]["additional_kwargs"]["lc_data"]["recall"] == RECALL
    else:
        result = await chat_handlers.run_chat_turn(request)
        assert all("memory_recall" not in str(msg) for msg in result["state"]["messages"])

    recall_mock.assert_awaited_once_with(request.message)
    assert not turn_model_context.get()
    for messages in received:
        notifications = [
            m for m in messages if m.additional_kwargs.get("lc_source") == "memory_recall"
        ]
        assert len(notifications) == int(has_recall)
        if has_recall:
            assert "I recall" in notifications[0].content
            assert messages.index(notifications[0]) < next(
                i for i, m in enumerate(messages) if m.content == request.message
            )
    assert len(received) == 2  # Recall survives both model calls in this ReAct loop.
    checkpoint = await graph.aget_state(config)
    assert [m.type for m in checkpoint.values["messages"]] == ["human", "ai", "tool", "ai"]
    assert [m.type for m in archived] == ["human", "ai", "tool", "ai"]
    assert all(m.additional_kwargs.get("lc_source") != "memory_recall" for m in archived)

    await chat_handlers.run_chat_turn(chat_handlers.ChatRequest(message="What next?"))
    assert not any(m.additional_kwargs.get("lc_source") == "memory_recall" for m in received[-1])
    assert recall_mock.await_count == 2


async def test_context_is_request_local_and_resets_on_cancellation(monkeypatch):
    async def fake_recall(message):
        await asyncio.sleep(0)
        return {"points": [{"point_id": message, "text": message, "source": None}]}

    monkeypatch.setattr(context, "recall", fake_recall)

    async def turn(message):
        async with context.assemble_turn_context(message) as notification:
            await asyncio.sleep(0)
            assert turn_model_context.get() == (notification,)
            assert (
                notification.additional_kwargs["lc_data"]["recall"]["points"][0]["text"] == message
            )
            raise asyncio.CancelledError()

    results = await asyncio.gather(turn("first"), turn("second"), return_exceptions=True)
    assert all(isinstance(result, asyncio.CancelledError) for result in results)
    assert not turn_model_context.get()
    with pytest.raises(RuntimeError):
        async with context.assemble_turn_context("failure"):
            raise RuntimeError("failed turn")
    assert not turn_model_context.get()


async def test_optional_recall_failure_continues_but_auth_failure_does_not(monkeypatch):
    monkeypatch.setattr(context, "recall", AsyncMock(side_effect=MemoryUnavailable()))
    async with context.assemble_turn_context("question") as notification:
        assert notification is None
        assert not turn_model_context.get()
    monkeypatch.setattr(context, "recall", AsyncMock(side_effect=PermissionError()))
    with pytest.raises(PermissionError):
        async with context.assemble_turn_context("question"):
            pytest.fail("Authorization failures must propagate")


async def test_transient_memory_reserves_space_in_trim_budget(monkeypatch):
    from utils.langgraph import build_model_node as shared_node

    monkeypatch.setenv("AGENT_MAX_INPUT_TOKENS", "4")
    model = AsyncMock()
    model.ainvoke.return_value = AIMessage("reply")
    node = shared_node(model, system_prompt="system", token_counter=len)
    memory = HumanMessage("recollection")
    token = turn_model_context.set((memory,))
    try:
        await node(
            {"messages": [HumanMessage("old"), AIMessage("old reply"), HumanMessage("latest")]}
        )
    finally:
        turn_model_context.reset(token)
    messages = model.ainvoke.await_args.args[0]
    assert len(messages) <= 4
    assert memory in messages
    assert messages[-1].content == "latest"
    assert not any(m.content == "old" for m in messages)
