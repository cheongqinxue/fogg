"""Tests for the explicit ReAct model/tool graph."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from unittest.mock import AsyncMock, Mock

import pytest
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import MemorySaver
from master import agent as agent_module


class FakeModel:
    def __init__(self, responses: Sequence[AIMessage]) -> None:
        self.responses = iter(responses)
        self.received: list[list[BaseMessage]] = []

    def bind_tools(self, _tools):
        return self

    async def ainvoke(self, messages: list[BaseMessage]) -> AIMessage:
        self.received.append(messages)
        return next(self.responses)

    def get_num_tokens_from_messages(self, messages: list[BaseMessage]) -> int:
        return len(messages)


@pytest.mark.asyncio
async def test_model_node_trims_history_and_keeps_system_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from langchain_core.messages import SystemMessage
    from master.nodes import build_model_node

    monkeypatch.setenv("AGENT_MAX_INPUT_TOKENS", "3")
    model = FakeModel([AIMessage(content="Ready")])
    node = build_model_node(model, system_prompt="Follow these instructions", token_counter=len)
    state = {
        "messages": [
            HumanMessage(content="old"),
            AIMessage(content="old reply"),
            HumanMessage(content="latest"),
        ]
    }
    await node(state)
    received = model.received[0]
    assert isinstance(received[0], SystemMessage)
    assert received[-1].content == "latest"
    assert len(received) <= 3
    assert all(message.content != "old" for message in received)


@pytest.mark.asyncio
async def test_model_node_combines_current_system_context_and_ignores_old_digest() -> None:
    from langchain_core.messages import SystemMessage
    from master.nodes import build_model_node
    from utils.model_context import turn_client_digest

    model = FakeModel([AIMessage(content="Ready")])
    node = build_model_node(model, system_prompt="Agent instructions", token_counter=len)
    request = HumanMessage(content="Show me Hakuba")
    token = turn_client_digest.set("Client sync status: pending")
    try:
        await node(
            {
                "messages": [SystemMessage("Old viewport: Singapore"), request],
                "tool_judge_feedback": "Search result was sufficient",
            }
        )
    finally:
        turn_client_digest.reset(token)

    system, user = model.received[0]
    assert isinstance(system, SystemMessage)
    assert "Agent instructions" in system.content
    assert "Client sync status: pending" in system.content
    assert "Search result was sufficient" in system.content
    assert "Singapore" not in system.content
    assert user == request


@pytest.mark.asyncio
async def test_model_node_omits_legacy_viewport_action_messages() -> None:
    from master.nodes import build_model_node

    action = HumanMessage(
        content="Map action map.viewport_changed at an old timestamp.",
        additional_kwargs={"kind": "user_action", "action": "map.viewport_changed"},
    )
    request = HumanMessage(content="Recommend somewhere for dinner.")
    model = FakeModel([AIMessage(content="Sure.")])
    node = build_model_node(model, system_prompt="system", token_counter=len)

    await node({"messages": [action, request]})

    assert request in model.received[0]
    assert all(message is not action for message in model.received[0])


@pytest.mark.asyncio
async def test_model_node_preserves_latest_user_request_when_tool_history_overflows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from master.nodes import build_model_node

    monkeypatch.setenv("AGENT_MAX_INPUT_TOKENS", "80")
    model = FakeModel([AIMessage(content="I will continue the requested research.")])

    def count_content(messages: Sequence[BaseMessage]) -> int:
        return sum(len(str(message.content)) for message in messages)

    node = build_model_node(
        model,
        system_prompt="system",
        token_counter=count_content,
    )
    request = HumanMessage(content="Research where locals in Busan go for supper.")
    state = {
        "messages": [
            request,
            AIMessage(content=""),
            ToolMessage(content="search result " * 100, tool_call_id="search-1"),
        ]
    }

    await node(state)

    received = model.received[0]
    assert received[0].content == "system"
    assert any(message is request for message in received)
    assert "Busan" in str(next(message.content for message in received if message is request))


@pytest.mark.asyncio
async def test_graph_runs_model_tool_model_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    model = FakeModel(
        [
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "echo_destination",
                        "args": {"name": "Paris", "priority": 1},
                        "id": "call-1",
                        "type": "tool_call",
                    }
                ],
            ),
            AIMessage(content="Noted Paris for your trip."),
        ]
    )
    monkeypatch.setattr(agent_module, "create_chat_model", lambda **_kwargs: model)
    monkeypatch.setattr("master.nodes.trim_messages", lambda messages, **_kwargs: messages)
    monkeypatch.setattr(agent_module, "get_checkpointer", lambda: MemorySaver())
    graph = agent_module.build_graph()

    result = await asyncio.wait_for(
        graph.ainvoke(
            {"messages": [HumanMessage(content="Remember Paris")]},
            config={"configurable": {"thread_id": "react-test"}},
        ),
        timeout=2,
    )

    messages = result["messages"]
    assert any(isinstance(message, ToolMessage) for message in messages)
    assert messages[-1].content == "Noted Paris for your trip."


@pytest.mark.asyncio
async def test_graph_ends_when_model_does_not_request_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = FakeModel([AIMessage(content="Hello.")])
    monkeypatch.setattr(agent_module, "create_chat_model", lambda **_kwargs: model)
    monkeypatch.setattr("master.nodes.trim_messages", lambda messages, **_kwargs: messages)
    monkeypatch.setattr(agent_module, "get_checkpointer", lambda: MemorySaver())
    graph = agent_module.build_graph()

    result = await asyncio.wait_for(
        graph.ainvoke(
            {"messages": [HumanMessage(content="Hi")]},
            config={"configurable": {"thread_id": "react-final-test"}},
        ),
        timeout=2,
    )

    assert result["messages"][-1].content == "Hello."


@pytest.mark.parametrize("streaming", [False, True], ids=["invoke", "sse"])
async def test_graph_reserves_a_tool_free_final_answer_on_each_turn(
    monkeypatch, streaming: bool
) -> None:
    from api.routes import chat_handlers
    from master.tool_judge import ToolJudge, UserIntent

    executions = []

    @tool
    async def lookup(priority: int) -> str:
        """Return a local fixture result."""
        executions.append(priority)
        return "Saved temple in Nagano."

    model = FakeModel(
        [
            AIMessage(
                content=content,
                tool_calls=[{"name": "lookup", "args": {"priority": 1}, "id": f"call-{index}"}],
            )
            for index, content in enumerate(
                ("", "Try the saved temple.", "", "The temple is in Nagano.")
            )
        ]
    )
    bind_tools = Mock(wraps=model.bind_tools)
    monkeypatch.setattr(model, "bind_tools", bind_tools)
    monkeypatch.setattr(agent_module, "get_tools", lambda: [lookup])
    monkeypatch.setattr(agent_module, "create_chat_model", lambda **_kwargs: model)
    monkeypatch.setattr(agent_module, "get_checkpointer", MemorySaver)
    graph = agent_module.build_graph()
    thread_id = "recursion-test"
    config = {"configurable": {"thread_id": thread_id}}
    if streaming:
        monkeypatch.setattr(chat_handlers, "get_graph", lambda: graph)
        monkeypatch.setattr(
            chat_handlers, "checkpoint_thread_id", AsyncMock(return_value=thread_id)
        )
        monkeypatch.setattr(chat_handlers, "append_messages", AsyncMock())
        monkeypatch.setattr("api.messages.persistence.append_messages", AsyncMock())
        monkeypatch.setattr(
            chat_handlers,
            "_assistant_done_payload",
            AsyncMock(return_value={"type": "assistant_done"}),
        )
        monkeypatch.setattr(
            ToolJudge,
            "analyze_intent",
            AsyncMock(
                return_value=UserIntent(
                    objective="Recommend a saved place",
                    explicit_requirements=[],
                    research_requested=False,
                )
            ),
        )

    for prompt, expected in (
        ("What can I visit?", "Try the saved temple."),
        ("Where is it?", "The temple is in Nagano."),
    ):
        if streaming:
            request = chat_handlers.ChatRequest(message=prompt)
            frames = [frame async for frame in chat_handlers.stream_chat_events(request)]
            assert '"type": "assistant_done"' in frames[-1]
            result = (await graph.aget_state(config)).values
        else:
            result = await graph.ainvoke({"messages": [HumanMessage(prompt)]}, config)
        assert result["messages"][-1].content == expected
        assert not result["messages"][-1].tool_calls
        final_input = model.received[-1]
        assert all(not isinstance(message, ToolMessage) for message in final_input)
        assert all(
            not message.tool_calls for message in final_input if isinstance(message, AIMessage)
        )
        assert "writing the final user-facing reply" in final_input[0].text
        assert "Saved temple in Nagano." in final_input[-1].text

    assert executions == [1, 1]
    assert bind_tools.call_count == 2


def test_final_answer_keeps_recall_but_omits_tool_errors_and_skips():
    from langchain_core.messages import add_notification_metadata
    from master.nodes import final_answer_history

    request = HumanMessage("What can I visit?")
    recall = add_notification_metadata(HumanMessage("Saved temple"), source="memory_recall")
    failed = ToolMessage("Search failed", tool_call_id="failed", status="error")
    skipped = ToolMessage("Tool call was not executed: enough evidence", tool_call_id="skipped")

    assert final_answer_history([request, recall, failed, skipped]) == [request, recall]


async def test_chat_turns_judge_only_their_own_intent_without_persisting_it(
    monkeypatch, account_context
) -> None:
    from api.messages.persistence import MessagePersistenceHandler
    from api.routes import chat_handlers
    from master.intent import turn_intent
    from master.tool_judge import ToolJudge, ToolJudgeVerdict, UserIntent

    @tool
    async def web_search(query: str, priority: int) -> str:
        """Return synthetic search evidence."""
        return f"Evidence for {query}"

    prompts = ["Where can I ski in Hakuba?", "Where can I eat in Busan?"]
    objectives = ["Find downhill ski options", "Find a local supper spot"]
    replies = ["Try a resort in Hakuba.", "Try a market in Busan."]
    planned = [
        AIMessage(
            "",
            tool_calls=[
                {
                    "name": "web_search",
                    "args": {"query": query, "priority": priority},
                    "id": f"{query}-{priority}",
                }
                for priority in (1, 2)
            ],
        )
        for query in ("Hakuba", "Busan")
    ]
    model = FakeModel(
        [
            message
            for plan, reply in zip(planned, replies, strict=True)
            for message in (plan, AIMessage(reply))
        ]
    )
    analyze = AsyncMock(
        side_effect=[
            UserIntent(objective=objective, explicit_requirements=[], research_requested=True)
            for objective in objectives
        ]
    )
    evaluate = AsyncMock(
        return_value=ToolJudgeVerdict(grade="A", decision="continue", comment="Enough evidence.")
    )
    archived = []
    persist = AsyncMock(side_effect=archived.extend)
    monkeypatch.setenv("FOGG_ENV", "test")
    monkeypatch.setenv("AGENT_LIMITED_TOOL_MAX_CONCURRENCY", "1")
    monkeypatch.setattr(ToolJudge, "analyze_intent", analyze)
    monkeypatch.setattr(ToolJudge, "evaluate", evaluate)
    monkeypatch.setattr(agent_module, "get_tools", lambda: [web_search])
    monkeypatch.setattr(agent_module, "create_chat_model", lambda **_kwargs: model)
    monkeypatch.setattr(agent_module, "get_checkpointer", MemorySaver)
    monkeypatch.setattr("master.nodes.get_active_tools", AsyncMock(return_value=[web_search]))
    monkeypatch.setattr("master.nodes.recall", AsyncMock(return_value=None))
    monkeypatch.setattr("api.messages.persistence.append_messages", persist)
    monkeypatch.setattr(chat_handlers, "append_messages", persist)
    monkeypatch.setattr(
        chat_handlers, "_assistant_done_payload", AsyncMock(return_value={"type": "assistant_done"})
    )
    graph = agent_module.build_graph()
    monkeypatch.setattr(chat_handlers, "get_graph", lambda: graph)
    config = {"configurable": {"thread_id": "intent-isolation"}}
    monkeypatch.setattr(
        chat_handlers,
        "_langgraph_config",
        AsyncMock(side_effect=lambda: {**config, "callbacks": [MessagePersistenceHandler()]}),
    )

    for prompt, objective, reply in zip(prompts, objectives, replies, strict=True):
        frames = [
            frame
            async for frame in chat_handlers.stream_chat_events(
                chat_handlers.ChatRequest(message=prompt)
            )
        ]
        assert '"type": "assistant_done"' in frames[-1]
        assert all(marker not in frame for marker in objectives for frame in frames)
        assert turn_intent.get() is None
        judge_input = evaluate.await_args.args[0]
        intent_notes = [
            message
            for message in judge_input
            if message.additional_kwargs.get("lc_source") == "turn_intent"
        ]
        assert len(intent_notes) == 1
        note = intent_notes[0]
        assert objective in note.text
        source = judge_input[judge_input.index(note) - 1]
        assert source.text == prompt
        assert note.additional_kwargs["lc_data"]["source_message_id"] == source.id

        checkpoint = await graph.aget_state(config)
        assert checkpoint.values["messages"][-1].text == reply
        assert all(marker not in repr(checkpoint.values) for marker in objectives)
        for message in [*checkpoint.values["messages"], *archived]:
            assert message.additional_kwargs.get("lc_source") != "turn_intent"
            assert all(marker not in message.text for marker in objectives)

    assert analyze.await_count == evaluate.await_count == 2
    for first_call, after_tools in zip(model.received[::2], model.received[1::2], strict=True):
        assert "Enough evidence." not in first_call[0].text
        assert "Enough evidence." in after_tools[0].text
    first_analysis, second_analysis = (call.args for call in analyze.await_args_list)
    assert first_analysis[0] == []
    assert [message.text for message in second_analysis[0]] == [prompts[0], replies[0]]
    assert [first_analysis[1].text, second_analysis[1].text] == prompts
    assert all(objectives[0] not in message.text for message in evaluate.await_args.args[0])
    assert [message.text for message in archived if isinstance(message, HumanMessage)] == prompts
    assert [
        message.text for message in archived if isinstance(message, AIMessage) and message.text
    ] == replies


async def test_new_turn_clears_feedback_from_an_interrupted_turn(monkeypatch, account_context):
    model = FakeModel([AIMessage("Fresh answer.")])
    recall = AsyncMock(return_value=None)
    monkeypatch.setattr("master.nodes.recall", recall)
    monkeypatch.setattr(agent_module, "get_tools", lambda: [])
    monkeypatch.setattr(agent_module, "create_chat_model", lambda **_kwargs: model)
    monkeypatch.setattr(agent_module, "get_checkpointer", MemorySaver)
    graph = agent_module.build_graph()
    config = {"configurable": {"thread_id": "interrupted-turn"}}

    old_feedback = "Old judge feedback about skiing"
    # The tools finished and checkpointed feedback before the stream stopped.
    await graph.aupdate_state(
        config,
        {
            "messages": [HumanMessage("Can I ski in Hakuba?")],
            "tool_judge_feedback": old_feedback,
        },
        as_node="tools",
    )
    assert (await graph.aget_state(config)).values["tool_judge_feedback"] == old_feedback

    result = await graph.ainvoke({"messages": [HumanMessage("What can I eat in Busan?")]}, config)

    assert recall.await_args.args[0]["tool_judge_feedback"] is None
    assert all(old_feedback not in message.text for message in model.received[0])
    assert any(message.text == "Can I ski in Hakuba?" for message in model.received[0])
    assert result["messages"][-1].text == "Fresh answer."
    assert result["tool_judge_feedback"] is None


async def _run_tool_error_graph(monkeypatch, test_tool, args):
    from langchain_core.messages import AIMessage
    from langgraph.graph import END, START, MessagesState, StateGraph
    from master.nodes import build_tool_node

    tool_call = AIMessage(
        content="",
        tool_calls=[
            {
                "name": test_tool.name,
                "args": {"priority": 1, **args},
                "id": "tool-error-call",
                "type": "tool_call",
            }
        ],
    )
    monkeypatch.setattr("master.nodes.get_tools", lambda: [test_tool])
    observed_by_agent = []

    async def agent_node(state):
        observed_by_agent.extend(
            message for message in state["messages"] if isinstance(message, ToolMessage)
        )
        return {}

    builder = StateGraph(MessagesState)
    builder.add_node("tools", build_tool_node())
    builder.add_node("agent", agent_node)
    builder.add_edge(START, "tools")
    builder.add_edge("tools", "agent")
    builder.add_edge("agent", END)
    graph = builder.compile()
    await graph.ainvoke({"messages": [tool_call]})
    return observed_by_agent


@pytest.mark.asyncio
async def test_validation_error_is_returned_to_agent_with_retry_guidance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from langchain_core.tools import tool
    from pydantic import Field
    from utils.tools import PrioritizedToolInput

    class StrictCountInput(PrioritizedToolInput):
        count: int = Field(description="Integer count required by this test tool.")

    @tool(args_schema=StrictCountInput)
    async def count_tool(count: int, priority: int) -> str:
        """Return the count supplied to the test tool."""
        return str(count)

    tool_messages = await _run_tool_error_graph(
        monkeypatch, count_tool, {"count": "not-an-integer", "priority": 1}
    )

    assert len(tool_messages) == 1
    assert tool_messages[0].status == "error"
    assert "count" in str(tool_messages[0].content)
    assert "Correct the invalid arguments and retry" in str(tool_messages[0].content)


@pytest.mark.asyncio
async def test_execution_error_is_returned_without_retry_instruction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from langchain_core.tools import tool
    from pydantic import Field
    from utils.tools import PrioritizedToolInput

    class FailingInput(PrioritizedToolInput):
        name: str = Field(description="Name parameter accepted by this test tool.")

    @tool(args_schema=FailingInput)
    async def failing_tool(name: str, priority: int) -> str:
        """Raise a predictable test execution error."""
        raise RuntimeError("service temporarily unavailable")

    tool_messages = await _run_tool_error_graph(
        monkeypatch, failing_tool, {"name": "Paris", "priority": 1}
    )

    assert len(tool_messages) == 1
    assert tool_messages[0].status == "error"
    assert "RuntimeError" in str(tool_messages[0].content)
    assert "service temporarily unavailable" in str(tool_messages[0].content)
    assert "retry" not in str(tool_messages[0].content).lower()
    assert "choose another approach" in str(tool_messages[0].content)


@pytest.mark.asyncio
async def test_disabled_tool_is_not_executed_and_error_returns_to_agent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from langchain_core.tools import tool
    from pydantic import Field
    from utils.tools import PrioritizedToolInput

    calls: list[str] = []

    class DisabledToolInput(PrioritizedToolInput):
        name: str = Field(description="Name used by the disabled-tool regression test.")

    @tool(args_schema=DisabledToolInput)
    async def disabled_test_tool(name: str, priority: int) -> str:
        """Tool that must not execute while disabled."""
        calls.append(name)
        return name

    async def no_active_tools(*, tools=None):
        return []

    monkeypatch.setattr("master.nodes.get_active_tools", no_active_tools)

    tool_messages = await _run_tool_error_graph(
        monkeypatch, disabled_test_tool, {"name": "must-not-run", "priority": 1}
    )

    assert calls == []
    assert len(tool_messages) == 1
    assert tool_messages[0].status == "error"
    assert "disabled for this user" in str(tool_messages[0].content)
    assert "another available tool" in str(tool_messages[0].content)


async def _run_tool_batch(monkeypatch, test_tool, calls):
    from langchain_core.messages import AIMessage
    from langgraph.graph import END, START, MessagesState, StateGraph
    from master.nodes import build_tool_node

    monkeypatch.setattr("master.nodes.get_tools", lambda: [test_tool])

    async def active_tools(*, tools=None):
        return [test_tool]

    monkeypatch.setattr("master.nodes.get_active_tools", active_tools)
    tool_call_message = AIMessage(content="", tool_calls=calls)
    observed: list[ToolMessage] = []

    async def agent_node(state):
        observed.extend(
            message for message in state["messages"] if isinstance(message, ToolMessage)
        )
        return {}

    builder = StateGraph(MessagesState)
    builder.add_node("tools", build_tool_node())
    builder.add_node("agent", agent_node)
    builder.add_edge(START, "tools")
    builder.add_edge("tools", "agent")
    builder.add_edge("agent", END)
    await builder.compile().ainvoke({"messages": [tool_call_message]})
    return observed


@pytest.mark.asyncio
async def test_parallel_tool_calls_execute_in_ascending_priority_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from langchain_core.tools import tool
    from pydantic import Field
    from utils.tools import PrioritizedToolInput

    execution_order: list[str] = []

    class OrderedInput(PrioritizedToolInput):
        value: str = Field(description="Value used to record execution order.")

    @tool(args_schema=OrderedInput)
    async def record_order(value: str, priority: int) -> str:
        """Record a value so this test can inspect call execution order."""
        execution_order.append(value)
        return value

    tool_messages = await _run_tool_batch(
        monkeypatch,
        record_order,
        [
            {
                "name": "record_order",
                "args": {"value": "second", "priority": 2},
                "id": "call-2",
                "type": "tool_call",
            },
            {
                "name": "record_order",
                "args": {"value": "first", "priority": 1},
                "id": "call-1",
                "type": "tool_call",
            },
        ],
    )

    assert execution_order == ["first", "second"]
    assert [message.tool_call_id for message in tool_messages] == ["call-2", "call-1"]
    assert all(message.status != "error" for message in tool_messages)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "args",
    [
        [{"value": "one", "priority": 1}, {"value": "two", "priority": 1}],
        [{"value": "one", "priority": 1}, {"value": "two"}],
    ],
    ids=["duplicate", "missing"],
)
async def test_parallel_tool_calls_with_invalid_priorities_return_retry_guidance(
    monkeypatch: pytest.MonkeyPatch,
    args: list[dict[str, object]],
) -> None:
    from langchain_core.tools import tool
    from pydantic import Field
    from utils.tools import PrioritizedToolInput

    execution_order: list[str] = []

    class OrderedInput(PrioritizedToolInput):
        value: str = Field(description="Value used to record whether execution happened.")

    @tool(args_schema=OrderedInput)
    async def record_order(value: str, priority: int) -> str:
        """Record an unexpected execution in this validation test."""
        execution_order.append(value)
        return value

    calls = [
        {"name": "record_order", "args": call_args, "id": f"call-{index}", "type": "tool_call"}
        for index, call_args in enumerate(args, start=1)
    ]
    messages = await _run_tool_batch(monkeypatch, record_order, calls)

    assert execution_order == []
    assert len(messages) == 2
    assert all(message.status == "error" for message in messages)
    assert all("positive integer `priority`" in str(message.content) for message in messages)
    assert all("retry the call or batch" in str(message.content) for message in messages)


def test_every_registered_tool_schema_exposes_priority() -> None:
    from master.tools import get_tools

    assert all("priority" in tool.args_schema.model_fields for tool in get_tools())
    assert all(tool.args_schema.model_fields["priority"].is_required() for tool in get_tools())


@pytest.mark.asyncio
async def test_single_tool_call_must_include_priority(monkeypatch: pytest.MonkeyPatch) -> None:
    from langchain_core.tools import tool
    from pydantic import Field
    from utils.tools import PrioritizedToolInput

    executions: list[str] = []

    class RequiredPriorityInput(PrioritizedToolInput):
        value: str = Field(description="Value recorded if execution proceeds.")

    @tool(args_schema=RequiredPriorityInput)
    async def record(value: str, priority: int) -> str:
        """Record the tool execution for this regression test."""
        executions.append(value)
        return value

    messages = await _run_tool_batch(
        monkeypatch,
        record,
        [{"name": "record", "args": {"value": "missing"}, "id": "call-1", "type": "tool_call"}],
    )

    assert executions == []
    assert len(messages) == 1
    assert messages[0].status == "error"
    assert "Every tool call needs a positive integer `priority`" in str(messages[0].content)
