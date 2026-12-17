"""Recall contracts, checkpoint inclusion, and archive exclusion."""

import asyncio
import json
from unittest.mock import AsyncMock

import pytest
from api.messages.persistence import MessagePersistenceHandler
from api.routes import chat_handlers
from backend.memory import (
    MemoryRecall,
    MemoryUnavailable,
    MessageSnippet,
    RecalledTurn,
    RecallUpdate,
    recall,
    service,
)
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import tools_condition
from master.nodes import build_model_node, recall_memory, start_turn
from master.state import AgentState
from master.tool_judge import ToolJudge

RECALL = MemoryRecall(messages=[MessageSnippet(hit=RecalledTurn(user="Wants to ski in Hakuba"))])


def test_legacy_recall_accepts_null_itineraries():
    assert MemoryRecall.model_validate({"itineraries": None}).itineraries == ()


async def test_memory_preserves_structured_recall(monkeypatch, account_context):
    update = RecallUpdate(memory=RECALL)
    search = AsyncMock(side_effect=[update, None])
    monkeypatch.setattr(service, "_search", search)
    message = HumanMessage("Where should I go?")
    state = {"messages": [message]}
    assert await recall(state) == update
    search.assert_awaited_once_with(message, state)
    assert await recall({"messages": [HumanMessage("No relevant memories")]}) is None


async def test_default_memory_has_no_indexed_points(account_context):
    assert await recall({"messages": []}) is None


async def test_memory_rejects_missing_credentials():
    from utils.authorization import request_credentials

    token = request_credentials.set(None)
    try:
        with pytest.raises(PermissionError):
            await recall("private question")
    finally:
        request_credentials.reset(token)


@pytest.mark.parametrize("has_recall", [False, True])
async def test_recall_is_checkpointed_but_not_archived(monkeypatch, has_recall, account_context):
    analyses = []
    cancelled = []

    async def analyze(self, history, user_message):
        analyses.append((list(history), user_message))
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.append(user_message.text)

    monkeypatch.setattr(ToolJudge, "analyze_intent", analyze)
    checked_link = ("archived-source", "a895c77e-a01b-42e0-9f80-6b1c27f0b124")
    recall_mock = AsyncMock(
        side_effect=[
            RecallUpdate(
                memory=RECALL if has_recall else None, checked_place_links=(checked_link,)
            ),
            None,
        ]
    )
    monkeypatch.setattr("master.nodes.recall", recall_mock)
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

    builder = StateGraph(AgentState)
    builder.add_node("recall", start_turn)
    builder.add_node(
        "agent", build_model_node(Model(), system_prompt="System", token_counter=len, tools=[])
    )
    builder.add_node("tools", tools)
    builder.add_edge(START, "recall")
    builder.add_edge("recall", "agent")
    builder.add_conditional_edges("agent", tools_condition, {"tools": "tools", END: END})
    builder.add_edge("tools", "agent")
    graph = builder.compile(checkpointer=MemorySaver())
    monkeypatch.setattr(chat_handlers, "get_graph", lambda: graph)
    config = {"configurable": {"thread_id": "test"}, "callbacks": [MessagePersistenceHandler()]}
    monkeypatch.setattr(chat_handlers, "_langgraph_config", AsyncMock(return_value=config))

    request = chat_handlers.ChatRequest(message="Recommend skiing")
    frames = [frame async for frame in chat_handlers.stream_chat_events(request)]
    events = [json.loads(frame[6:]) for frame in frames if frame.startswith("data: ")]
    recalls = [event for event in events if event["type"] == "memory_recall"]
    assert len(recalls) == int(has_recall)
    if has_recall:
        assert recalls[0]["message"]["data"]["additional_kwargs"]["lc_data"][
            "recall"
        ] == RECALL.model_dump(mode="json")

    assert recall_mock.await_count == 1
    assert recall_mock.await_args.args[0]["messages"][0].content == request.message
    for messages in received:
        notifications = [
            m for m in messages if m.additional_kwargs.get("lc_source") == "memory_recall"
        ]
        assert len(notifications) == int(has_recall)
        if has_recall:
            assert "I recall" in notifications[0].content
            assert "## Message snippets" in notifications[0].content
            assert "User: Wants to ski in Hakuba" in notifications[0].content
            assert messages.index(notifications[0]) > next(
                i for i, m in enumerate(messages) if m.content == request.message
            )
    assert len(received) == 2  # Recall survives both model calls in this ReAct loop.
    checkpoint = await graph.aget_state(config)
    assert checkpoint.values["checked_recall_place_links"] == [list(checked_link)]
    assert [m.type for m in checkpoint.values["messages"]] == [
        "human",
        *(["human"] if has_recall else []),
        "ai",
        "tool",
        "ai",
    ]
    assert [m.type for m in archived] == ["human", "ai", "tool", "ai"]
    assert all(m.additional_kwargs.get("lc_source") != "memory_recall" for m in archived)

    next_request = chat_handlers.ChatRequest(message="What next?")
    frames = [frame async for frame in chat_handlers.stream_chat_events(next_request)]
    events = [json.loads(frame[6:]) for frame in frames if frame.startswith("data: ")]
    assert not any(event["type"] == "memory_recall" for event in events)
    assert sum(
        m.additional_kwargs.get("lc_source") == "memory_recall" for m in received[-1]
    ) == int(has_recall)
    assert len(recall_mock.await_args.args[0]["messages"]) == 5 + int(has_recall)
    assert recall_mock.await_args.args[0]["checked_recall_place_links"] == [list(checked_link)]
    assert recall_mock.await_count == 2
    assert [(msg.text, [prior.text for prior in history]) for history, msg in analyses] == [
        ("Recommend skiing", []),
        ("What next?", ["Recommend skiing", "Try Hakuba"]),
    ]
    assert cancelled == ["Recommend skiing", "What next?"]


async def test_optional_recall_failure_continues_but_auth_failure_does_not(
    monkeypatch, account_context
):
    state = AgentState(messages=[HumanMessage("question")], tool_judge_feedback=None)
    monkeypatch.setattr("master.nodes.recall", AsyncMock(side_effect=MemoryUnavailable()))
    assert await recall_memory(state) == {}
    monkeypatch.setattr("master.nodes.recall", AsyncMock(side_effect=PermissionError()))
    with pytest.raises(PermissionError):
        await recall_memory(state)


async def test_recall_notification_cannot_displace_latest_user_request(monkeypatch):
    from langchain_core.messages import add_notification_metadata

    monkeypatch.setenv("AGENT_MAX_INPUT_TOKENS", "2")
    model = AsyncMock()
    model.ainvoke.return_value = AIMessage("reply")
    node = build_model_node(model, system_prompt="system", token_counter=len, tools=[])
    notification = add_notification_metadata(HumanMessage("recollection"), source="memory_recall")
    await node(
        {
            "messages": [
                HumanMessage("old"),
                AIMessage("old reply"),
                HumanMessage("latest"),
                notification,
            ]
        }
    )
    messages = model.ainvoke.await_args.args[0]
    assert [message.content for message in messages] == ["system", "latest"]
