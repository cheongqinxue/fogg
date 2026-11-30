"""Master agent nodes backed by the reusable LangGraph utilities."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage, trim_messages
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from utils.model_context import turn_model_context
from utils.settings import get_settings

from master.tool_execution import PriorityToolExecutor
from master.tools import get_active_tools, get_tools


def build_model_node(
    model: Runnable[Any, Any],
    *,
    system_prompt: str,
    token_counter: Callable[[Sequence[Any]], int],
    tools: Sequence[BaseTool] | None = None,
):
    """Build the master model node, assembling and trimming its full input here."""

    async def select_tools():
        return await get_active_tools(tools=get_tools() if tools is None else tools)

    async def call_model(state):
        messages = state.get("messages") or []
        # Older checkpoints may still contain synthetic viewport-action messages.
        # They are no longer part of the agent's product context.
        model_state = {
            **state,
            "messages": [
                message
                for message in messages
                if (getattr(message, "additional_kwargs", None) or {}).get("kind") != "user_action"
            ],
        }
        system_message = SystemMessage(content=system_prompt)
        history = model_state["messages"]
        transient_context = turn_model_context.get()
        max_tokens = get_settings().agent_max_input_tokens
        max_tokens = max(
            1,
            max_tokens - token_counter(transient_context) if transient_context else max_tokens,
        )
        prompt_messages = trim_messages(
            [system_message, *history],
            max_tokens=max_tokens,
            strategy="last",
            token_counter=token_counter,
            include_system=True,
            start_on="human",
        )

        # Keep the current request as the anchor when older turns and tool results
        # consume the budget. Retain as much of this active turn as will fit.
        latest_human_index = next(
            (
                index
                for index in range(len(history) - 1, -1, -1)
                if isinstance(history[index], HumanMessage)
            ),
            None,
        )
        latest_human = history[latest_human_index] if latest_human_index is not None else None
        if latest_human is not None and not any(
            message is latest_human for message in prompt_messages
        ):
            active_turn = history[latest_human_index:]
            active_turn = trim_messages(
                active_turn,
                max_tokens=max(1, max_tokens - token_counter([system_message])),
                strategy="last",
                token_counter=token_counter,
                include_system=False,
                start_on="human",
            )
            if not any(isinstance(message, HumanMessage) for message in active_turn):
                active_turn = [history[latest_human_index]]
            prompt_messages = [system_message, *active_turn]

        if transient_context:
            index = next(
                (i for i, message in enumerate(prompt_messages) if message is latest_human), 1
            )
            prompt_messages[index:index] = transient_context
        feedback = model_state.get("tool_judge_feedback")
        if feedback:
            prompt_messages.append(
                SystemMessage(
                    content=f"Internal tool-judge feedback (not a user message):\n{feedback}"
                )
            )

        available_tools = await select_tools()
        model_for_turn = model.bind_tools(list(available_tools)) if available_tools else model
        response = await model_for_turn.ainvoke(prompt_messages)
        result = {"messages": [response]}
        return {**result, "tool_judge_feedback": None}

    return call_model


def build_tool_node(
    tools=None,
    *,
    judge=None,
    max_concurrency: int | None = None,
):
    """Build a priority scheduler with request-scoped tool activation."""
    registered_tools = list(get_tools() if tools is None else tools)

    async def select_active_tools(candidate_tools):
        return await get_active_tools(tools=candidate_tools)

    executor = PriorityToolExecutor(
        registered_tools,
        judge=judge,
        max_concurrency=max_concurrency,
        active_tool_selector=select_active_tools,
    )

    return executor


__all__ = ["build_model_node", "build_tool_node"]
