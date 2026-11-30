"""Turn-local model inputs that must never become graph state or history."""

from contextvars import ContextVar

from langchain_core.messages import BaseMessage

turn_model_context: ContextVar[tuple[BaseMessage, ...]] = ContextVar(
    "turn_model_context", default=()
)
turn_client_digest: ContextVar[str | None] = ContextVar("turn_client_digest", default=None)
