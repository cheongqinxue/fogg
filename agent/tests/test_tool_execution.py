"""Offline tests for priority-aware tool scheduling and judging."""

from __future__ import annotations

import asyncio

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph
from pydantic import Field

from master.intent import turn_intent, turn_intent_scope
from master.tool_execution import PriorityToolExecutor
from master.tool_judge import ToolJudge, ToolJudgeUnavailable, ToolJudgeVerdict, UserIntent
from master.state import AgentState
from utils.tools import PrioritizedToolInput, capture_tool_io


def _limited_tool(name: str, seen: list[str], *, delay: float = 0):
    class SearchInput(PrioritizedToolInput):
        query: str = Field(description="Search query for this offline test tool.")

    async def invoke(query: str, priority: int) -> str:
        if delay:
            await asyncio.sleep(delay)
        seen.append(query)
        return f"result: {query}"

    invoke.__name__ = name
    invoke.__doc__ = "Offline fake search tool."
    return tool(args_schema=SearchInput)(capture_tool_io(invoke))


def _call(name: str, call_id: str, priority: object, query: str = "search") -> dict:
    return {
        "name": name,
        "args": {"query": query, "priority": priority},
        "id": call_id,
        "type": "tool_call",
    }


class FakeJudge:
    def __init__(self, verdicts: list[ToolJudgeVerdict]) -> None:
        self.verdicts = iter(verdicts)
        self.evaluations: list[tuple[list, list[dict]]] = []

    async def evaluate(self, messages, pending_calls):
        self.evaluations.append((messages, pending_calls))
        return next(self.verdicts)


@pytest.fixture(autouse=True)
async def intent_scope(monkeypatch):
    async def analyze(self, history, user_message):
        return UserIntent(
            objective=user_message.text, explicit_requirements=[], research_requested=True
        )

    monkeypatch.setattr(ToolJudge, "analyze_intent", analyze)
    async with turn_intent_scope():
        yield


def _start_intent(messages):
    scope = turn_intent.get()
    assert scope is not None
    for message in messages:
        if isinstance(message, HumanMessage) and message.id is None:
            message.id = "request"
    scope.start(messages)
    return scope


async def _run_executor(executor, messages):
    _start_intent(messages)
    builder = StateGraph(AgentState)
    builder.add_node("tools", executor)
    builder.add_edge(START, "tools")
    builder.add_edge("tools", END)
    return await builder.compile().ainvoke({"messages": messages})


async def _stream_executor_events(executor, messages):
    _start_intent(messages)
    builder = StateGraph(AgentState)
    builder.add_node("tools", executor)
    builder.add_edge(START, "tools")
    builder.add_edge("tools", END)
    events = []
    async for event in builder.compile().astream_events({"messages": messages}, version="v2"):
        if event["event"] == "on_custom_event":
            events.append((event["name"], event["data"]))
    return events


def _tool_messages(result):
    return [message for message in result["messages"] if isinstance(message, ToolMessage)]


@pytest.mark.asyncio
async def test_limited_overflow_runs_top_priority_then_continues_on_judge() -> None:
    seen: list[str] = []
    search = _limited_tool("places_text_search", seen)
    judge = FakeJudge(
        [
            ToolJudgeVerdict(grade="B", decision="continue", comment="Checking another source."),
            ToolJudgeVerdict(
                grade="A", decision="continue", comment="The results answer the request."
            ),
        ]
    )
    calls = [
        _call(search.name, "c3", 3, "third"),
        _call(search.name, "c1", 1, "first"),
        _call(search.name, "c2", 2, "second"),
    ]
    executor = PriorityToolExecutor([search], judge=judge, max_concurrency=1)

    result = await _run_executor(
        executor,
        [HumanMessage(content="Find useful results"), AIMessage(content="", tool_calls=calls)],
    )

    assert seen == ["first", "second"]
    assert len(judge.evaluations) == 2
    first_evaluation, second_evaluation = judge.evaluations
    first_tool_requests = next(
        message.tool_calls
        for message in first_evaluation[0]
        if isinstance(message, AIMessage) and message.tool_calls
    )
    second_tool_requests = next(
        message.tool_calls
        for message in second_evaluation[0]
        if isinstance(message, AIMessage) and message.tool_calls
    )
    assert [call["id"] for call in first_tool_requests] == ["c1"]
    assert [call["id"] for call in second_tool_requests] == ["c1", "c2"]
    tool_messages = _tool_messages(result)
    assert [m.tool_call_id for m in tool_messages] == ["c3", "c1", "c2"]
    assert "not executed" in str(tool_messages[0].content)
    assert "Checking another source" in result["tool_judge_feedback"]
    assert "The results answer the request" in result["tool_judge_feedback"]


@pytest.mark.asyncio
async def test_intent_runs_concurrently_and_is_reused_on_replan(monkeypatch) -> None:
    seen: list[str] = []
    criteria_started = asyncio.Event()
    first_result_ready = asyncio.Event()
    release_intent = asyncio.Event()

    analyses = []

    async def analyze(self, history, user_message):
        analyses.append(user_message.text)
        criteria_started.set()
        await release_intent.wait()
        return UserIntent(
            objective=user_message.text, explicit_requirements=[], research_requested=True
        )

    monkeypatch.setattr(ToolJudge, "analyze_intent", analyze)

    class SearchInput(PrioritizedToolInput):
        query: str = Field(description="Search query for this offline test tool.")

    async def delayed_invoke(query: str, priority: int) -> str:
        await criteria_started.wait()
        seen.append(query)
        first_result_ready.set()
        return "found it"

    delayed_invoke.__name__ = "places_search_nearby"
    delayed_invoke.__doc__ = "Offline fake search tool."
    search = tool(args_schema=SearchInput)(capture_tool_io(delayed_invoke))
    judge = FakeJudge(
        [
            ToolJudgeVerdict(grade="C", decision="replan", comment="Try a different source."),
            ToolJudgeVerdict(grade="A", decision="continue", comment="Enough results."),
        ]
    )
    calls = [
        _call(search.name, "c1", 1, "first"),
        _call(search.name, "c2", 2, "second"),
    ]

    executor = PriorityToolExecutor([search], judge=judge, max_concurrency=1)
    request = HumanMessage(content="Search")
    execution = asyncio.create_task(
        _run_executor(executor, [request, AIMessage(content="", tool_calls=calls)])
    )
    try:
        await asyncio.wait_for(first_result_ready.wait(), timeout=1)
        assert seen == ["first"]
        assert judge.evaluations == []
    finally:
        release_intent.set()
        result = await asyncio.wait_for(execution, timeout=1)
    assert "replan" in result["tool_judge_feedback"]
    assert all(
        message.additional_kwargs.get("lc_source") != "turn_intent"
        for message in result["messages"]
    )

    next_calls = [_call(search.name, "c3", 1, "replanned"), _call(search.name, "c4", 2, "skip")]
    result = await _run_executor(
        executor, [*result["messages"], AIMessage(content="", tool_calls=next_calls)]
    )
    assert seen == ["first", "replanned"]
    assert analyses == ["Search"]
    assert "not executed" in _tool_messages(result)[-1].text
    for messages, _ in judge.evaluations:
        notification_index = next(
            index
            for index, message in enumerate(messages)
            if message.additional_kwargs.get("lc_source") == "turn_intent"
        )
        assert messages[notification_index - 1].id == request.id


@pytest.mark.asyncio
async def test_judge_failure_preserves_results_and_fails_open() -> None:
    seen: list[str] = []
    search = _limited_tool("places_search_nearby", seen)

    class FailingJudge(FakeJudge):
        async def evaluate(self, messages, pending_calls):
            raise RuntimeError("local judge unavailable")

    calls = [
        _call(search.name, "c1", 1, "first"),
        _call(search.name, "c2", 2, "second"),
    ]
    result = await _run_executor(
        PriorityToolExecutor([search], judge=FailingJudge([]), max_concurrency=1),
        [HumanMessage(content="Search"), AIMessage(content="", tool_calls=calls)],
    )

    assert seen == ["first", "second"]
    assert [message.status for message in _tool_messages(result)] == ["success", "success"]
    assert "evaluation failed" in result["tool_judge_feedback"].lower()


@pytest.mark.parametrize("failure", [ToolJudgeUnavailable, TimeoutError])
async def test_unavailable_intent_preserves_results_without_judging(monkeypatch, failure):
    async def analyze(self, history, user_message):
        raise failure()

    monkeypatch.setattr(ToolJudge, "analyze_intent", analyze)
    seen: list[str] = []
    search = _limited_tool("web_search", seen)
    judge = FakeJudge([])
    executor = PriorityToolExecutor([search], judge=judge, max_concurrency=1)
    calls = [_call(search.name, "c1", 1, "first"), _call(search.name, "c2", 2, "second")]
    result = await _run_executor(
        executor, [HumanMessage("Search"), AIMessage("", tool_calls=calls)]
    )
    assert seen == ["first", "second"]
    assert [message.text for message in _tool_messages(result)] == [
        "result: first",
        "result: second",
    ]
    assert "intent analysis was unavailable" in result["tool_judge_feedback"]
    assert judge.evaluations == []


@pytest.mark.asyncio
async def test_imperfect_priorities_sort_stably_and_still_execute() -> None:
    seen: list[str] = []
    search = _limited_tool("places_text_search", seen)
    web = _limited_tool("web_search", seen)
    missing = _call(web.name, "missing", None, "missing")
    del missing["args"]["priority"]
    calls = [
        _call(search.name, "z", "zulu", "zulu"),
        _call(web.name, "ten", "10", "ten"),
        _call(search.name, "first-two", "2", "first two"),
        _call(web.name, "second-two", 2, "second two"),
        missing,
        _call(search.name, "a", "Alpha", "alpha"),
        _call(search.name, "object", {"unexpected": 1}, "object"),
    ]

    result = await _run_executor(
        PriorityToolExecutor([search, web], max_concurrency=1),
        [AIMessage(content="", tool_calls=calls)],
    )

    assert seen == ["first two", "second two", "ten", "alpha", "zulu", "missing", "object"]
    assert [message.tool_call_id for message in _tool_messages(result)] == [
        call["id"] for call in calls
    ]
    assert all(message.status == "success" for message in _tool_messages(result))
    assert result["messages"][0].tool_calls == calls


@pytest.mark.asyncio
async def test_non_overflow_batch_does_not_invoke_judge() -> None:
    seen: list[str] = []
    search = _limited_tool("places_text_search", seen)
    judge = FakeJudge([])
    calls = [_call(search.name, "c1", 1)]

    result = await _run_executor(
        PriorityToolExecutor([search], judge=judge, max_concurrency=1),
        [HumanMessage(content="Search"), AIMessage(content="", tool_calls=calls)],
    )

    assert seen == ["search"]
    assert result["tool_judge_feedback"] is None
    assert judge.evaluations == []
    assert isinstance(_tool_messages(result)[0], ToolMessage)


@pytest.mark.asyncio
async def test_overflow_emits_safe_evaluation_progress_and_comment_events() -> None:
    seen: list[str] = []
    search = _limited_tool("web_search", seen)
    judge = FakeJudge(
        [ToolJudgeVerdict(grade="A", decision="continue", comment="The results are sufficient.")]
    )
    events = await _stream_executor_events(
        PriorityToolExecutor([search], judge=judge, max_concurrency=1),
        [
            HumanMessage(content="Search both topics."),
            AIMessage(
                content="",
                tool_calls=[
                    _call(search.name, "call-1", 1, "first"),
                    _call(search.name, "call-2", 2, "second"),
                ],
            ),
        ],
    )

    assert [(name, data.get("phase"), data.get("status")) for name, data in events[:2]] == [
        ("evaluation_progress", "judging", "started"),
        ("evaluation_progress", "judging", "completed"),
    ]
    assert len(events) == 3
    wave_ids = {data["wave_id"] for _, data in events}
    assert len(wave_ids) == 1
    assert events[-1] == (
        "evaluation_comment",
        {"wave_id": next(iter(wave_ids)), "comment": "The results are sufficient."},
    )
