"""Turn-scoped intent analysis for tool evaluation."""

import asyncio
import logging
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from contextvars import ContextVar

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, add_notification_metadata

from master.tool_judge import ToolJudge, ToolJudgeUnavailable, UserIntent

logger = logging.getLogger(__name__)


class TurnIntent:
    """Own one analysis task and bind its result to a user message in this turn."""

    def __init__(self) -> None:
        self.task: asyncio.Task[UserIntent | None] | None = None
        self.user_message_id: str | None = None

    def start(self, messages: Sequence[BaseMessage]) -> None:
        """Start once using the current user input and preceding dialogue."""
        if self.task is not None:
            return
        dialogue = [
            message
            for message in messages
            if not message.additional_kwargs.get("lc_source")
            and message.additional_kwargs.get("kind") != "user_action"
            and (
                isinstance(message, HumanMessage)
                or isinstance(message, AIMessage)
                and not (message.tool_calls or message.invalid_tool_calls)
                and not message.additional_kwargs.get("function_call")
                and bool(message.text.strip())
            )
        ]
        if not dialogue or not isinstance(user_message := dialogue[-1], HumanMessage):
            return
        self.user_message_id = user_message.id
        self.task = asyncio.create_task(self._analyze(dialogue[:-1], user_message))

    @staticmethod
    async def _analyze(history: list[BaseMessage], user_message: HumanMessage) -> UserIntent | None:
        try:
            async with asyncio.timeout(15):
                return await ToolJudge().analyze_intent(history, user_message)
        except (TimeoutError, ToolJudgeUnavailable):
            logger.warning("Turn intent analysis unavailable")
            return None

    def attach(self, messages: list[BaseMessage], intent: UserIntent) -> list[BaseMessage] | None:
        """Insert the intent after its user message in a judge-only copy."""
        for index, message in enumerate(messages):
            if (
                self.user_message_id is not None
                and message.id == self.user_message_id
                and isinstance(message, HumanMessage)
            ):
                note = add_notification_metadata(
                    HumanMessage(content=f"Internal turn intent: {intent.model_dump_json()}"),
                    source="turn_intent",
                    data={"source_message_id": self.user_message_id},
                )
                return [*messages[: index + 1], note, *messages[index + 1 :]]
        return None


turn_intent: ContextVar[TurnIntent | None] = ContextVar("turn_intent", default=None)


@asynccontextmanager
async def turn_intent_scope() -> AsyncGenerator[None]:
    """Own intent task cancellation for one graph invocation."""
    scope = TurnIntent()
    token = turn_intent.set(scope)
    try:
        yield
    finally:
        turn_intent.reset(token)
        if scope.task is not None:
            scope.task.cancel()
            await asyncio.gather(scope.task, return_exceptions=True)
