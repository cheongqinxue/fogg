"""Typed state carried between the ReAct model and tool nodes."""

from typing import NotRequired

from langgraph.graph import MessagesState
from langgraph.managed import RemainingSteps


class AgentState(MessagesState):
    """Conversation state plus ephemeral internal tool-evaluation feedback."""

    tool_judge_feedback: str | None
    checked_recall_place_links: NotRequired[list[list[str]]]
    remaining_steps: NotRequired[RemainingSteps]
