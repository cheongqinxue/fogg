"""Request credentials and lazy account resolution at protected data boundaries."""

from contextvars import ContextVar
from dataclasses import dataclass, field
from uuid import UUID


class AuthorizationDenied(PermissionError):
    """Credentials are missing, invalid, or expired at a protected boundary."""


@dataclass(frozen=True)
class RequestCredentials:
    """Transport credentials; never place these in model state, logs, or checkpoints."""

    authorization: str = field(repr=False)
    kind: str = "web"


request_credentials: ContextVar[RequestCredentials | None] = ContextVar(
    "request_credentials", default=None
)


def require_credentials() -> RequestCredentials:
    credentials = request_credentials.get()
    if credentials is None:
        raise AuthorizationDenied("Authenticated request credentials are required")
    return credentials


async def authorized_account_id(*, connection=None) -> UUID:
    """Verify credentials immediately before accessing account-owned data."""
    credentials = require_credentials()
    scheme, separator, token = credentials.authorization.partition(" ")
    if scheme.lower() != "bearer" or not separator or not token.strip():
        raise AuthorizationDenied("A bearer credential is required")
    if credentials.kind == "extension":
        from backend.extension_auth import get_extension_access_account_id

        account_id = await get_extension_access_account_id(
            token.strip(), **({"connection": connection} if connection is not None else {})
        )
    elif credentials.kind == "web":
        from utils.identity import verify_identity_token

        account_id = await verify_identity_token(
            token.strip(), **({"connection": connection} if connection is not None else {})
        )
    else:
        raise AuthorizationDenied("Unsupported credential kind")
    if account_id is None:
        raise AuthorizationDenied("Invalid or expired credentials")
    return UUID(account_id)
