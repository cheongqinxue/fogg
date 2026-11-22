"""FOGG web authorization and token exchange for browser extensions."""

from typing import Annotated, Literal
from urllib.parse import urlencode, urlsplit

from backend.extension_auth import (
    exchange_code,
    issue_code,
    revoke_extension_session,
    rotate_credentials,
)
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr, StringConstraints
from utils.identity import session_endpoints_enabled
from utils.settings import get_settings

from api.auth import WEB_SESSION_COOKIE, require_web_origin
from api.routes.account_auth import SessionResponse, _AuthRoute

ClientID = Annotated[str, StringConstraints(pattern=r"^[a-z0-9-]{1,64}$")]
Proof = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9._~-]{43,128}$")]
Redirect = Annotated[str, StringConstraints(min_length=1, max_length=2048)]
Credential = Annotated[SecretStr, Field(min_length=1, max_length=256)]

router = APIRouter(prefix="/auth/extension", tags=["auth"], route_class=_AuthRoute)


class AuthorizationRequest(BaseModel):
    client_id: ClientID
    redirect_uri: Redirect
    state: Proof
    code_challenge: Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{43}$")]
    code_challenge_method: Literal["S256"]


class CodeGrant(BaseModel):
    grant_type: Literal["authorization_code"]
    client_id: ClientID
    redirect_uri: Redirect
    code: Credential
    code_verifier: Proof


class RefreshGrant(BaseModel):
    grant_type: Literal["refresh_token"]
    client_id: ClientID
    refresh_token: Credential


class LogoutRequest(BaseModel):
    client_id: ClientID
    refresh_token: Credential


class AuthorizationResponse(BaseModel):
    redirect_url: str


class ExtensionSessionResponse(SessionResponse):
    refresh_token: str


def _registered_callback(client_id: str) -> str | None:
    if not session_endpoints_enabled():
        return None
    callback = get_settings().extension_auth_callbacks.get(client_id)
    if callback:
        parts = urlsplit(callback)
        if (
            parts.scheme == "https"
            and parts.hostname
            and not parts.username
            and not parts.password
            and not parts.query
            and not parts.fragment
        ):
            return callback
    return None


@router.post("/authorize", response_model=AuthorizationResponse)
async def authorize(body: AuthorizationRequest, request: Request, response: Response):
    require_web_origin(request)
    if _registered_callback(body.client_id) != body.redirect_uri:
        raise HTTPException(400, "Invalid extension callback.")
    web_token = request.cookies.get(WEB_SESSION_COOKIE)
    grant = (
        await issue_code(web_token, body.client_id, body.redirect_uri, body.code_challenge)
        if web_token
        else None
    )
    if grant is None:
        raise HTTPException(401, "Sign in to connect the extension.")
    code, account_id = grant
    request.state.account_id = account_id
    response.headers["Cache-Control"] = "no-store"
    return AuthorizationResponse(
        redirect_url=body.redirect_uri + "?" + urlencode({"code": code, "state": body.state})
    )


@router.post("/token", response_model=ExtensionSessionResponse)
async def token(
    body: Annotated[CodeGrant | RefreshGrant, Field(discriminator="grant_type")],
    response: Response,
    request: Request,
):
    callback = _registered_callback(body.client_id)
    session = None
    if callback and isinstance(body, RefreshGrant):
        session = await rotate_credentials(body.client_id, body.refresh_token.get_secret_value())
    elif isinstance(body, CodeGrant) and callback == body.redirect_uri:
        session = await exchange_code(
            body.client_id, body.redirect_uri, body.code.get_secret_value(), body.code_verifier
        )
    if session is None:
        return JSONResponse(
            {"error": "invalid_grant"}, status_code=400, headers={"Cache-Control": "no-store"}
        )
    request.state.account_id = session.account_id
    response.headers["Cache-Control"] = "no-store"
    return ExtensionSessionResponse.model_validate(session, from_attributes=True)


@router.post("/logout", status_code=204)
async def logout(body: LogoutRequest, request: Request, response: Response) -> None:
    if _registered_callback(body.client_id):
        account_id = await revoke_extension_session(
            body.client_id, body.refresh_token.get_secret_value()
        )
        if account_id is not None:
            request.state.account_id = account_id
    response.headers["Cache-Control"] = "no-store"
