"""Reusable LLM-as-a-judge for evaluating limited tool-search batches."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Literal, TypeVar, cast

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, Field
from utils.model import create_chat_model
from utils.settings import get_settings

logger = logging.getLogger(__name__)
_Schema = TypeVar("_Schema", bound=BaseModel)


class EvaluationCriteria(BaseModel):
    """Explicit objectives against which the gathered results will be judged."""

    objectives: list[str] = Field(min_length=1, max_length=12)


class ToolJudgeVerdict(BaseModel):
    """Structured evaluation and queue decision returned to the tool executor."""

    grade: Literal["A", "B", "C", "D"]
    decision: Literal["continue", "replan"]
    comment: str = Field(min_length=1, max_length=500)


class ToolJudgeUnavailable(RuntimeError):
    """Criteria generation or evaluation failed after configured attempts."""


_CRITERIA_PROMPT = """You are the tool-results evaluator for a travel assistant.

Identify explicit requirements in the latest user request, the purpose those requirements
serve in context, and what would count as meaningful progress. Treat earlier conversation
only as context for the latest request. Do not invent requirements. Represent each distinct
user objective once.
"""

_EVALUATION_PROMPT = """You judge a travel assistant's search results.

Judge only the latest user's request, using the criteria in the final instruction. Grade:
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
    """Generate objectives once and judge each completed limited-tool wave."""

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

    async def create_criteria(
        self,
        messages: list[BaseMessage],
        initial_calls: list[dict[str, Any]],
    ) -> EvaluationCriteria:
        return await self._invoke_schema(
            EvaluationCriteria,
            _CRITERIA_PROMPT,
            messages,
            (
                "Derive the evaluation criteria for the latest user request from the "
                "conversation above. Use these initial tool calls as context:\n"
                f"{json.dumps(initial_calls, ensure_ascii=False, default=str)}"
            ),
        )

    async def evaluate(
        self,
        messages: list[BaseMessage],
        criteria: EvaluationCriteria,
        pending_calls: list[dict[str, Any]],
    ) -> ToolJudgeVerdict:
        return await self._invoke_schema(
            ToolJudgeVerdict,
            _EVALUATION_PROMPT,
            messages,
            (
                "Evaluate the conversation and tool results above against these criteria:\n"
                f"{criteria.model_dump_json()}\n\n"
                "Remaining queued tool calls, if any:\n"
                f"{json.dumps(pending_calls, ensure_ascii=False, default=str)}"
            ),
        )


__all__ = [
    "EvaluationCriteria",
    "ToolJudge",
    "ToolJudgeUnavailable",
    "ToolJudgeVerdict",
]
