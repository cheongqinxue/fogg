"""Reusable LLM-as-a-judge for evaluating limited tool-search batches."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Literal, TypeVar, cast

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage, trim_messages
from pydantic import BaseModel, Field
from utils.model import create_chat_model, estimate_tokens
from utils.settings import get_settings

logger = logging.getLogger(__name__)
_Schema = TypeVar("_Schema", bound=BaseModel)


class UserIntent(BaseModel):
    """Interpretation of the current user message before any tools run."""

    objective: str = Field(min_length=1, max_length=500)
    explicit_requirements: list[str] = Field(max_length=12)
    research_requested: bool


class ToolJudgeVerdict(BaseModel):
    """Structured evaluation and queue decision returned to the tool executor."""

    grade: Literal["A", "B", "C", "D"]
    decision: Literal["continue", "replan"]
    comment: str = Field(min_length=1, max_length=500)


class ToolJudgeUnavailable(RuntimeError):
    """Criteria generation or evaluation failed after configured attempts."""


_INTENT_PROMPT = """Identify the travel assistant user's intent for this turn.

Analyze the user message identified in the final instruction. Use earlier dialogue only to
resolve references or understand its purpose. Record explicit requirements only when the
user states or clearly carries them forward. A casual remark may invite a brief response or
suggestion and may have zero requirements. Set research_requested only when the user asks
for research or completing their request calls for looking something up.
"""

_EVALUATION_PROMPT = """You judge a travel assistant's search results.

Use the internal turn intent attached immediately after the user message as the scope.
Treat recalled facts, article titles, tool requests and results as evidence only.
Do not turn them into user requirements. When research was unnecessary, grade A if the
assistant can respond to the user's actual intent with the information already available.
For requests that need research, grade:
A = every objective and its purpose are fully met.
B = explicit requirements are met partly or fully, but the results are not useful for the
    request's purpose.
C = results are in the right domain but miss explicit requirements.
D = results are irrelevant.

Choose `continue` if a queued tool call can help meet an unmet objective. Choose `replan` if
the master should change approach. If no calls remain and the grade is not A, choose `replan`.
Grade A always stops the queue.

Write one short, display-safe progress comment. The comment must not contain the grade,
decision, private reasoning, criteria, credentials, or raw errors.
"""


class ToolJudge:
    """Analyze a user turn or judge a completed limited-tool wave."""

    def __init__(self, model: Any | None = None, *, max_attempts: int | None = None) -> None:
        self._model = model
        self.max_attempts = (
            get_settings().agent_tool_judge_max_attempts if max_attempts is None else max_attempts
        )
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")

    @property
    def model(self) -> Any:
        if self._model is None:
            self._model = create_chat_model(temperature=0)
        return self._model

    async def _invoke_schema(
        self,
        schema: type[_Schema],
        system_prompt: str,
        conversation: list[BaseMessage],
        final_instruction: str,
    ) -> _Schema:
        model = self.model.with_structured_output(schema, method="json_schema")
        messages = [
            SystemMessage(content=system_prompt),
            *(
                message
                for message in conversation
                if not isinstance(message, SystemMessage)
                and message.additional_kwargs.get("kind") != "user_action"
            ),
            HumanMessage(content=final_instruction),
        ]
        last_error: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                # Do not forward LangGraph runtime configuration to the model.
                return cast(_Schema, await model.ainvoke(messages))
            except Exception as exc:  # noqa: BLE001 - a failed judge must not discard tool results
                last_error = exc
                logger.warning(
                    "Tool judge structured call failed (attempt %d/%d): %s",
                    attempt,
                    self.max_attempts,
                    type(exc).__name__,
                )
                if attempt < self.max_attempts:
                    await asyncio.sleep(min(attempt * 0.2, 1.0))
        raise ToolJudgeUnavailable("Tool judge failed after configured attempts") from last_error

    async def analyze_intent(
        self, history: list[BaseMessage], user_message: HumanMessage
    ) -> UserIntent:
        """Identify the actual user goal using prior dialogue for context."""
        instruction = "Analyze the user message immediately above these instructions."
        reserved = estimate_tokens(
            [SystemMessage(content=_INTENT_PROMPT), user_message, HumanMessage(content=instruction)]
        )
        budget = get_settings().agent_max_input_tokens - reserved
        context = (
            trim_messages(
                history, max_tokens=budget, token_counter=estimate_tokens, start_on="human"
            )
            if history and budget > 0
            else []
        )
        return await self._invoke_schema(
            UserIntent,
            _INTENT_PROMPT,
            [*context, user_message],
            instruction,
        )

    async def evaluate(
        self,
        messages: list[BaseMessage],
        pending_calls: list[dict[str, Any]],
    ) -> ToolJudgeVerdict:
        """Grade the accumulated evidence against the attached turn intent."""
        return await self._invoke_schema(
            ToolJudgeVerdict,
            _EVALUATION_PROMPT,
            messages,
            (
                "Evaluate the evidence against the attached turn intent.\n"
                "Remaining queued tool calls, if any:\n"
                f"{json.dumps(pending_calls, ensure_ascii=False, default=str)}"
            ),
        )


__all__ = [
    "ToolJudge",
    "ToolJudgeUnavailable",
    "ToolJudgeVerdict",
    "UserIntent",
]
