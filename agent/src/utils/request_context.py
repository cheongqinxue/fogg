"""Request correlation and verified actor metadata for logging.

Data authorization uses utils.authorization and re-verifies request credentials.
"""

from __future__ import annotations

from contextvars import ContextVar

request_account_id: ContextVar[str | None] = ContextVar("request_account_id")
request_id_context: ContextVar[str | None] = ContextVar("request_id", default=None)


def require_request_account_id() -> str:
    """Return the request account or fail before accessing account data."""
    account_id = request_account_id.get(None)
    if not account_id:
        raise RuntimeError("An account is required for this operation.")
    return account_id
