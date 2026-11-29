"""Authenticated idea capture and inbox routes."""

from __future__ import annotations

import base64
from collections.abc import Callable, Coroutine
from datetime import datetime
from uuid import UUID

from backend.ideas import get_idea, list_ideas
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from ideas._models import IdeaCapture, IdeaCaptureResponse, IdeaInboxItem, IdeaInboxResponse
from ideas.service import save_capture

from api.auth import authenticated_account_id, authenticated_extension_account_id


class _IdeasRoute(APIRoute):
    """Keep captured page content out of request validation responses."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[None, None, Response]]:
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                return await handler(request)
            except RequestValidationError as exc:
                raise HTTPException(422, "Check the idea capture fields and try again.") from exc

        return handle


router = APIRouter(prefix="/ideas", tags=["ideas"], route_class=_IdeasRoute)
_PAGE_SIZE = 50


def _encode_cursor(created_at: datetime, idea_id: UUID) -> str:
    value = f"{created_at.isoformat()}|{idea_id}"
    return base64.urlsafe_b64encode(value.encode()).decode().rstrip("=")


def _decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        value = base64.urlsafe_b64decode(padded.encode()).decode()
        created_at, idea_id = value.split("|", maxsplit=1)
        return datetime.fromisoformat(created_at), UUID(idea_id)
    except (ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Invalid ideas cursor") from exc


@router.post("", response_model=IdeaCaptureResponse)
async def post_idea_capture(
    body: IdeaCapture,
    response: Response,
    account_id: str = Depends(authenticated_extension_account_id),
) -> IdeaCaptureResponse:
    """Save an extension capture to the inbox before any checks or enrichment run."""
    record, created = await save_capture(account_id, body)
    response.status_code = 201 if created else 200
    return IdeaCaptureResponse(idea=IdeaInboxItem.from_record(record), created=created)


@router.get("", response_model=IdeaInboxResponse)
async def get_ideas(
    account_id: str = Depends(authenticated_account_id),
    cursor: str | None = Query(default=None, max_length=256),
) -> IdeaInboxResponse:
    """List the authenticated account's newest idea captures."""
    before = _decode_cursor(cursor) if cursor else None
    rows = await list_ideas(account_id, before=before, limit=_PAGE_SIZE + 1)
    has_more = len(rows) > _PAGE_SIZE
    visible_rows = rows[:_PAGE_SIZE]
    next_cursor = (
        _encode_cursor(visible_rows[-1]["created_at"], visible_rows[-1]["idea_id"])
        if has_more and visible_rows
        else None
    )
    return IdeaInboxResponse(
        items=[IdeaInboxItem.from_record(row) for row in visible_rows],
        next_cursor=next_cursor,
    )


@router.get("/{idea_id}", response_model=IdeaInboxItem)
async def get_idea_item(
    idea_id: UUID,
    account_id: str = Depends(authenticated_account_id),
) -> IdeaInboxItem:
    """Read a single inbox item without exposing another account's records."""
    record = await get_idea(account_id, idea_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Idea not found")
    return IdeaInboxItem.from_record(record)


__all__ = ["router"]
