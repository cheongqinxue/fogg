"""Tests for the judge's conversational input format and structured outputs."""

from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from master.tool_judge import ToolJudge, ToolJudgeVerdict, UserIntent
from pydantic import BaseModel


class ResponsesModel:
    def __init__(self, responses: list[BaseModel]) -> None:
        self.responses = iter(responses)
        self.inputs: list[list[BaseMessage]] = []
        self.schemas: list[type[BaseModel]] = []

    def with_structured_output(self, schema: type[BaseModel], *, method: str):
        assert method == "json_schema"
        self.schemas.append(schema)
        return self

    async def ainvoke(self, messages):
        self.inputs.append(messages)
        result = next(self.responses)
        assert isinstance(result, self.schemas[-1])
        return result


@pytest.mark.asyncio
async def test_analysis_pins_the_current_user_message():
    intent = UserIntent(
        objective="Respond to interest in Japan", explicit_requirements=[], research_requested=False
    )
    model = ResponsesModel([intent])
    judge = ToolJudge(model, max_attempts=1)
    history = [
        HumanMessage(content="What is the latest index value?"),
        AIMessage(content="I found the latest figure."),
    ]
    user_message = HumanMessage(content="Hey, Japan is interesting.")

    assert await judge.analyze_intent(history, user_message) == intent
    sent = model.inputs[0]
    assert isinstance(sent[0], SystemMessage)
    assert sent[1:-1] == [*history, user_message]
    assert "user message immediately above" in sent[-1].text


@pytest.mark.asyncio
async def test_evaluation_receives_normal_tool_messages_and_attached_intent():
    model = ResponsesModel(
        [
            ToolJudgeVerdict(
                grade="A", decision="continue", comment="The results answer the request."
            ),
        ]
    )
    judge = ToolJudge(model, max_attempts=1)
    conversation = [
        HumanMessage(content="Find the answer."),
        HumanMessage(content="Internal turn intent: find the requested fact."),
        AIMessage(content="", tool_calls=[]),
        ToolMessage(content="The requested result.", tool_call_id="call-1"),
    ]
    verdict = await judge.evaluate(conversation, [])

    sent = model.inputs[0]
    assert sent[1:-1] == conversation
    assert isinstance(sent[-1], HumanMessage)
    assert "Remaining queued tool calls" in sent[-1].text
    assert "The requested result" not in sent[-1].text
    assert model.schemas == [ToolJudgeVerdict]
    assert verdict.grade == "A"
