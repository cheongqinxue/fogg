"""Turn-local client context for the model."""

from contextvars import ContextVar

turn_client_digest: ContextVar[str | None] = ContextVar("turn_client_digest", default=None)
