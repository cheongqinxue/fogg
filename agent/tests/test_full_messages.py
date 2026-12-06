"""Full message fidelity, completed-node durability, pagination, and replay."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from api.messages.history import list_ui_messages
from api.routes import chat_handlers
from backend.messages import (
    AgentChatMessage,
    append_messages,
    list_messages,
    load_message_chain,
    serialize_message,
)
from langchain_core.messages import (
    AIMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
    add_notification_metadata,
    message_to_dict,
    messages_from_dict,
)
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import tools_condition


def example_chain():
    return [
        SystemMessage("Current viewport", additional_kwargs={"kind": "client_context"}),
        HumanMessage(content=[{"type": "text", "text": "Find somewhere to eat"}]),
        AIMessage(
            "",
            tool_calls=[
                {"name": "places", "args": {"query": "supper"}, "id": "call-1", "type": "tool_call"}
            ],
            response_metadata={"model": "mock"},
        ),
        ToolMessage(
            "Two places",
            tool_call_id="call-1",
            artifact={"places": [{"id": "p-1"}]},
            status="success",
        ),
        add_notification_metadata(
            HumanMessage("Saved capture idea-1"),
            source="idea_ingestion",
            data={"idea_id": "idea-1", "status": "quarantined"},
        ),
        AIMessage(
            "Here are your options",
            usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
        ),
    ]


def test_serialization_preserves_full_messages_and_notification_metadata():
    chain = example_chain()
    payloads = [serialize_message(message) for message in chain]
    restored = messages_from_dict(payloads)
    assert [message_to_dict(message) for message in restored] == payloads
    assert all(message.id for message in restored)
    assert serialize_message(chain[0])["data"]["id"] == payloads[0]["data"]["id"]


def test_agent_chat_message_round_trip_preserves_langchain_subtype_payload():
    original = AIMessage(
        "",
        tool_calls=[
            {"name": "places", "args": {"query": "supper"}, "id": "call-1", "type": "tool_call"}
        ],
        response_metadata={"model": "mock"},
    )
    expected_payload = serialize_message(original)

    record = AgentChatMessage(message=original)
    restored = AgentChatMessage.model_validate(
        {
            "id": 12,
            "account_id": "54e73cc4-4311-46e0-8339-2041b8c299fc",
            "message_id": original.id,
            "message": expected_payload,
            "created_at": "2026-12-01T10:00:00Z",
        }
    )

    assert isinstance(record.message, AIMessage)
    assert isinstance(restored.message, AIMessage)
    assert serialize_message(restored.message) == expected_payload
    assert restored.model_dump(mode="json")["message"] == expected_payload
    assert AgentChatMessage.model_validate_json(restored.model_dump_json()) == restored
    assert restored.id == 12


@pytest.mark.parametrize("fail_after_tool", [False, True])
async def test_completed_graph_nodes_are_saved_with_their_full_messages(
    monkeypatch,
    fail_after_tool,
    account_context,
):
    saved = []
    calls = 0

    async def persist(messages):
        saved.extend(serialize_message(message) for message in messages)

    async def agent(state):
        nonlocal calls
        calls += 1
        if calls == 1:
            return {
                "messages": [
                    AIMessage(
                        "",
                        tool_calls=[
                            {"name": "places", "args": {}, "id": "call-1", "type": "tool_call"}
                        ],
                    )
                ]
            }
        if fail_after_tool:
            raise RuntimeError("Model unavailable after tool completed")
        return {"messages": [AIMessage("Result", response_metadata={"model": "mock"})]}

    async def tools(state):
        return {
            "messages": [ToolMessage("Place found", tool_call_id="call-1", artifact={"id": "p-1"})]
        }

    builder = StateGraph(MessagesState)
    builder.add_node("agent", agent)
    builder.add_node("tools", tools)
    builder.add_edge(START, "agent")
    builder.add_conditional_edges("agent", tools_condition, {"tools": "tools", END: END})
    builder.add_edge("tools", "agent")
    graph = builder.compile(checkpointer=MemorySaver())

    async def thread():
        return "test-account"

    async def done():
        return {"type": "assistant_done"}

    monkeypatch.setattr(chat_handlers, "checkpoint_thread_id", thread)
    monkeypatch.setattr(chat_handlers, "get_graph", lambda: graph)
    monkeypatch.setattr(chat_handlers, "recall", AsyncMock(return_value=None))
    monkeypatch.setattr(chat_handlers, "append_messages", persist)
    monkeypatch.setattr("api.messages.persistence.append_messages", persist)
    monkeypatch.setattr(chat_handlers, "_assistant_done_payload", done)

    async def run():
        async for _ in chat_handlers.stream_chat_events(chat_handlers.ChatRequest(message="Hello")):
            pass

    if fail_after_tool:
        with pytest.raises(RuntimeError, match="Model unavailable"):
            await run()
    else:
        await run()
    assert [payload["type"] for payload in saved] == (
        ["human", "ai", "tool"] if fail_after_tool else ["human", "ai", "tool", "ai"]
    )
    snapshot = await graph.aget_state({"configurable": {"thread_id": "test-account"}})
    assert [message_to_dict(message) for message in snapshot.values["messages"]] == saved


@pytest.mark.integration
async def test_database_replays_all_message_types_and_upserts_stable_ids(
    isolated_storage_account,
    authenticated_storage_session,
):
    from backend.database import get_pool

    chain = example_chain()
    rows = await append_messages(chain)
    assert all(isinstance(row, AgentChatMessage) for row in rows)
    await append_messages(chain)
    assert [message_to_dict(message) for message in await load_message_chain()] == [
        message_to_dict(message) for message in chain
    ]
    chain[-1].content = "Updated final answer"
    await append_messages([chain[-1]])
    history = await list_ui_messages()
    assert [message.role for message in history.messages] == [
        "system",
        "user",
        "assistant",
        "tool",
        "user",
        "assistant",
    ]
    assert history.messages[4].message["data"]["additional_kwargs"]["lc_source"] == "idea_ingestion"
    assert history.messages[-1].text == "Updated final answer"
    assert [message.id for message in history.messages] == [str(row.id) for row in rows]
    assert [message_to_dict(message) for message in await load_message_chain()] == [
        message_to_dict(message) for message in chain
    ]
    assert len((await list_messages())[0]) == 6
    first_id = rows[0].id
    assert await list_messages(first_id) == ([], False)
    async with get_pool().connection() as conn:
        second = uuid4()
        await conn.execute("INSERT INTO users(account_id) VALUES (%s)", (second,))
    await authenticated_storage_session(second)
    assert await load_message_chain() == []
    assert await list_messages() == ([], False)
