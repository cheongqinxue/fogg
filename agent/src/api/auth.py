"""Resolve FOGG identity and enforce the web origin on cookie writes."""

from __future__ import annotations

from backend.extension_auth import get_extension_access_account_id
from fastapi import Header, HTTPException, Request, status
from psycopg import Error as PostgresError
from psycopg_pool import PoolTimeout
from utils.identity import (
    IdentityConfigurationError,
    IdentityProviderUnavailable,
    verify_identity_token,
)
from utils.settings import get_settings
from utils.request_context import request_account_id
from utils.authorization import RequestCredentials, request_credentials

WEB_SESSION_COOKIE = "fogg_session"
WEB_COOKIE_AGE = 30 * 24 * 60 * 60
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def require_web_origin(request: Request) -> None:
    settings = get_settings()
    origin = settings.session_web_origin
    if settings.fogg_env == "prod" and not origin.startswith("https://"):
        raise HTTPException(status_code=503, detail="Web sign-in is unavailable.")
    if not origin or request.headers.get("origin") != origin:
        raise HTTPException(status_code=403, detail="Request origin is not allowed.")


def parse_bearer_token(authorization: str | None) -> str | None:
    """Read the token from the Authorization header when supplied."""
    if authorization is not None:
        scheme, separator, credentials = authorization.partition(" ")
        if scheme.lower() != "bearer" or not separator or not credentials.strip():
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authorization must use a bearer token",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return credentials.strip()
    return None


async def authenticated_account_id(
    authorization: str | None = Header(default=None), request: Request = None
) -> str:
    """Return the verified ID for the current request."""
    token = parse_bearer_token(authorization)
    touch = False
    if token is None and request is not None:
        token = request.cookies.get(WEB_SESSION_COOKIE)
        if token and request.method not in _SAFE_METHODS:
            require_web_origin(request)
            touch = not request.url.path.endswith("/layout/sync")
    try:
        account_id = (
            await verify_identity_token(token, touch=True)
            if touch
            else await verify_identity_token(token)
        )
    except (IdentityConfigurationError, IdentityProviderUnavailable) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Identity verification is unavailable",
        ) from exc

    if account_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer token is invalid or expired",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if request is not None:
        request.state.account_id = account_id
        request_account_id.set(account_id)
        if token:
            request_credentials.set(RequestCredentials(f"Bearer {token}", kind="web"))
    return account_id


def require_path_account_id(path_account_id: str, verified_account_id: str) -> str:
    """Ensure the legacy user path agrees with the UID verified from the token."""
    cleaned = path_account_id.strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="account_id required")
    if cleaned != verified_account_id:
        raise HTTPException(status_code=403, detail="account_id does not match authenticated user")
    return verified_account_id


async def authenticated_extension_account_id(
    authorization: str | None = Header(default=None),
    request: Request = None,
) -> str:
    """Resolve a browser extension access token without accepting web sessions."""
    token = parse_bearer_token(authorization)
    if token is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A browser extension access token is required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        account_id = await get_extension_access_account_id(token)
    except (PostgresError, PoolTimeout) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Identity verification is unavailable",
        ) from exc
    if account_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Extension access token is invalid or expired",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if request is not None:
        request.state.account_id = account_id
        request_account_id.set(account_id)
        request_credentials.set(RequestCredentials(f"Bearer {token}", kind="extension"))
    return account_id
