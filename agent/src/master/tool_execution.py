"""Priority-aware execution and evaluation of master-agent tool batches."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any
from uuid import uuid4

from langchain_core.callbacks.manager import adispatch_custom_event
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool
from langgraph.prebuilt import ToolNode
from langgraph.prebuilt.tool_node import ToolInvocationError
from pydantic import Field, TypeAdapter, ValidationError

from master.intent import turn_intent
from master.tool_judge import (
    ToolJudge,
    ToolJudgeVerdict,
)
from master.tools import LIMITED_CONCURRENCY_TOOL_NAMES
from utils.settings import get_settings

logger = logging.getLogger(__name__)
_TOOL_PRIORITY = TypeAdapter(Annotated[int, Field(ge=1)])


def _priority_key(call: dict[str, Any]) -> tuple[int, Decimal | str]:
    """Sort numbers first, then text, then calls without a sortable priority."""
    value = call["args"].get("priority")
    if isinstance(value, (int, float, str)) and not isinstance(value, bool):
        try:
            number = Decimal(str(value))
        except InvalidOperation:
            pass
        else:
            if number.is_finite():
                return 0, number
    if isinstance(value, str) and (text := value.strip()):
        return 1, text.casefold()
    return 2, ""


def _blocked_tool_message(call: dict[str, Any]) -> ToolMessage:
    name = call.get("name")
    return ToolMessage(
        content=(
            f"Tool {name!r} is disabled for this user or unavailable. "
            "Explain that it is unavailable or choose another available tool."
        ),
        tool_call_id=call["id"],
        name=name,
        status="error",
    )


def _skipped_tool_message(call: dict[str, Any], reason: str) -> ToolMessage:
    return ToolMessage(
        content=f"Tool call was not executed: {reason}",
        tool_call_id=call["id"],
        name=call.get("name"),
        status="success",
    )


async def _dispatch_event(name: str, payload: dict[str, Any], config: RunnableConfig) -> None:
    """Emit optional SSE/tracing progress without affecting tool execution."""
    try:
        await adispatch_custom_event(name, payload, config=config)
    except Exception:
        logger.debug("Could not dispatch %s progress event", name, exc_info=True)


class PriorityToolExecutor(ToolNode):
    """Run tool calls by priority, judge overflow, and preserve all call outcomes."""

    def __init__(
        self,
        tools: list[BaseTool],
        *,
        judge: ToolJudge | Any | None = None,
        max_concurrency: int | None = None,
        active_tool_selector: Callable[[list[BaseTool]], Awaitable[list[BaseTool]]] | None = None,
    ) -> None:
        registered_tools = list(tools)
        super().__init__(registered_tools, handle_tool_errors=_tool_error_message)
        self.tools = registered_tools
        self.judge = judge
        self.max_concurrency = (
            get_settings().agent_limited_tool_max_concurrency
            if max_concurrency is None
            else max_concurrency
        )
        self.active_tool_selector = active_tool_selector
        if self.max_concurrency < 1:
            raise ValueError("max_concurrency must be at least 1")

    def _judge(self) -> ToolJudge | Any:
        if self.judge is None:
            self.judge = ToolJudge()
        return self.judge

    async def _execute_calls(
        self,
        state: dict[str, Any],
        calls: list[dict[str, Any]],
        *,
        config: RunnableConfig,
        runtime: Any,
    ) -> dict[str, ToolMessage]:
        if not calls:
            return {}
        messages: list[BaseMessage] = state.get("messages") or []
        invocation_calls = []
        for call in calls:
            schema = self.tools_by_name[call["name"]].get_input_schema()
            if "priority" not in schema.model_fields:
                invocation_calls.append(call)
                continue
            # Priority is scheduling metadata. Repair it on the invocation copy
            # while leaving LangGraph to validate the other arguments normally.
            args = call["args"]
            try:
                priority = _TOOL_PRIORITY.validate_python(args.get("priority"))
            except ValidationError:
                priority = 1
            invocation_calls.append({**call, "args": {**args, "priority": priority}})
        assistant_message = messages[-1].model_copy(update={"tool_calls": invocation_calls})
        result = await super()._afunc(
            {**state, "messages": [*messages[:-1], assistant_message]}, config, runtime
        )
        return {
            message.tool_call_id: message
            for message in result.get("messages", [])
            if isinstance(message, ToolMessage)
        }

    async def _judge_wave(
        self,
        judge: Any,
        wave_id: str,
        messages: list[BaseMessage],
        pending_calls: list[dict[str, Any]],
        *,
        config: RunnableConfig,
    ) -> ToolJudgeVerdict:
        await _dispatch_event(
            "evaluation_progress",
            {"wave_id": wave_id, "phase": "judging", "status": "started"},
            config,
        )
        try:
            verdict = await judge.evaluate(messages, pending_calls)
        except Exception:
            await _dispatch_event(
                "evaluation_progress",
                {"wave_id": wave_id, "phase": "judging", "status": "failed"},
                config,
            )
            raise
        await _dispatch_event(
            "evaluation_progress",
            {"wave_id": wave_id, "phase": "judging", "status": "completed"},
            config,
        )
        await _dispatch_event(
            "evaluation_comment",
            {"wave_id": wave_id, "comment": verdict.comment},
            config,
        )
        return verdict

    async def _afunc(
        self, state: dict[str, Any], config: RunnableConfig, runtime: Any
    ) -> dict[str, Any]:
        messages: list[BaseMessage] = state.get("messages") or []
        last_message = messages[-1] if messages else None
        calls: list[dict[str, Any]] = getattr(last_message, "tool_calls", None) or []
        if not calls or last_message is None:
            return {"messages": [], "tool_judge_feedback": None}

        active_tools = await self._active_tools()
        active_names = {tool.name for tool in active_tools}
        registered_names = {tool.name for tool in self.tools}
        known_active = active_names & registered_names
        ordered_calls = sorted(calls, key=_priority_key)
        results: dict[str, ToolMessage] = {}
        active_calls = []
        for call in ordered_calls:
            if call.get("name") not in known_active:
                results[call["id"]] = _blocked_tool_message(call)
            else:
                active_calls.append(call)

        limited_calls = [
            call for call in active_calls if call.get("name") in LIMITED_CONCURRENCY_TOOL_NAMES
        ]
        if len(limited_calls) <= self.max_concurrency:
            results.update(
                await self._execute_calls(state, active_calls, config=config, runtime=runtime)
            )
            return {
                "messages": [results[call["id"]] for call in calls],
                "tool_judge_feedback": None,
            }

        feedback: list[str] = []
        first_wave_id = uuid4().hex
        scope = turn_intent.get()
        intent_task = scope.task if scope else None
        waiting_for_intent = intent_task is not None and not intent_task.done()
        if waiting_for_intent:
            await _dispatch_event(
                "evaluation_progress",
                {
                    "wave_id": first_wave_id,
                    "phase": "criteria_generation",
                    "status": "started",
                },
                config,
            )
        first_limited = limited_calls[: self.max_concurrency]
        queued_ids = {call["id"] for call in limited_calls[self.max_concurrency :]}
        first_wave = [call for call in active_calls if call["id"] not in queued_ids]
        results.update(await self._execute_calls(state, first_wave, config=config, runtime=runtime))

        intent = await asyncio.shield(intent_task) if intent_task is not None else None
        judge_messages = scope.attach(messages, intent) if scope and intent is not None else None
        if waiting_for_intent:
            await _dispatch_event(
                "evaluation_progress",
                {
                    "wave_id": first_wave_id,
                    "phase": "criteria_generation",
                    "status": "completed" if judge_messages is not None else "failed",
                },
                config,
            )
        if judge_messages is None:
            feedback.append(
                "Turn intent analysis was unavailable. Tool results are "
                "preserved and the queued limited-concurrency calls were executed in priority "
                "order. Use the observed outputs to decide whether further research is needed."
            )
            for offset in range(self.max_concurrency, len(limited_calls), self.max_concurrency):
                wave = limited_calls[offset : offset + self.max_concurrency]
                results.update(
                    await self._execute_calls(state, wave, config=config, runtime=runtime)
                )
        else:
            judge = self._judge()
            executed_limited = len(first_limited)
            working_messages = self._messages_with_results(judge_messages, calls, results)
            verdict_history: list[str] = []
            wave_id = first_wave_id

            while True:
                pending = limited_calls[executed_limited:]
                try:
                    verdict = await self._judge_wave(
                        judge,
                        wave_id,
                        working_messages,
                        pending,
                        config=config,
                    )
                except Exception:
                    feedback.append(
                        "Tool evaluation failed after retries. Existing results are preserved "
                        "and the remaining queued limited-concurrency calls were executed in "
                        "priority order. Use their outputs to decide what to do next."
                    )
                    for offset in range(executed_limited, len(limited_calls), self.max_concurrency):
                        wave = limited_calls[offset : offset + self.max_concurrency]
                        results.update(
                            await self._execute_calls(state, wave, config=config, runtime=runtime)
                        )
                        executed_limited += len(wave)
                    break

                decision = "stop" if verdict.grade == "A" else verdict.decision
                verdict_history.append(
                    f"Grade {verdict.grade}; action {decision}; judge comment: {verdict.comment}"
                )
                if verdict.grade == "A":
                    for call in pending:
                        results[call["id"]] = _skipped_tool_message(
                            call,
                            "the judge found the collected results sufficient; use those results to answer.",
                        )
                    break
                if decision == "replan":
                    for call in pending:
                        results[call["id"]] = _skipped_tool_message(
                            call,
                            "the judge recommends changing the search approach; review its feedback before choosing new calls.",
                        )
                    break
                if not pending:
                    feedback.append(
                        "The judge recommends continuing, but the original priority queue is "
                        "exhausted. Review the judge feedback and replan if more evidence is needed."
                    )
                    break

                wave = pending[: self.max_concurrency]
                results.update(
                    await self._execute_calls(state, wave, config=config, runtime=runtime)
                )
                executed_limited += len(wave)
                working_messages = self._messages_with_results(judge_messages, calls, results)
                wave_id = uuid4().hex

            if verdict_history:
                feedback.append(self._format_verdict_history(verdict_history))

        return {
            "messages": [results[call["id"]] for call in calls],
            "tool_judge_feedback": "\n\n".join(feedback) if feedback else None,
        }

    async def _active_tools(self) -> list[BaseTool]:
        """Override point for request-scoped activation in the master node builder."""
        if self.active_tool_selector is None:
            return self.tools
        return await self.active_tool_selector(self.tools)

    @staticmethod
    def _messages_with_results(
        messages: list[BaseMessage],
        calls: list[dict[str, Any]],
        results: dict[str, ToolMessage],
    ) -> list[BaseMessage]:
        executed_calls = [call for call in calls if call["id"] in results]
        conversation = list(messages)
        if conversation and isinstance(conversation[-1], AIMessage):
            assistant_message = conversation[-1]
            conversation[-1] = AIMessage(
                content=assistant_message.content,
                tool_calls=executed_calls,
                id=assistant_message.id,
                name=assistant_message.name,
                response_metadata=assistant_message.response_metadata,
            )
        return [*conversation, *(results[call["id"]] for call in executed_calls)]

    @staticmethod
    def _format_verdict_history(verdicts: list[str]) -> str:
        return "Search evaluation feedback for the master agent:\n" + "\n".join(
            f"- {verdict}" for verdict in verdicts
        )


__all__ = ["PriorityToolExecutor"]


def _tool_error_message(error: Exception) -> str:
    if isinstance(error, ToolInvocationError):
        return (
            f"{error.message}\nCorrect the invalid arguments and retry the tool call; "
            "do not repeat the same invalid arguments."
        )
    return (
        f"Tool execution failed ({type(error).__name__}): {error}. "
        "Use this information to explain the failure or choose another approach."
    )
