"""Streaming chat endpoint for authenticated browser extensions."""

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from api.auth import authenticated_extension_account_id
from api.messages.history import MessageHistoryResponse, list_ui_messages
from api.routes.chat_handlers import ChatRequest, chat_stream_response

router = APIRouter(prefix="/extension/chat", tags=["extension-chat"])


@router.get("/messages", response_model=MessageHistoryResponse)
async def get_extension_messages(
    account_id: str = Depends(authenticated_extension_account_id),
    cursor: str | None = Query(default=None, description="Opaque cursor for older messages."),
) -> MessageHistoryResponse:
    """Read one page from the verified account's shared conversation."""
    try:
        return await list_ui_messages(cursor)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/stream", response_class=StreamingResponse)
async def post_extension_chat_stream(
    body: ChatRequest,
    account_id: str = Depends(authenticated_extension_account_id),
) -> StreamingResponse:
    """Stream the normal FOGG agent turn using the extension's verified account."""
    return chat_stream_response(body)


__all__ = ["router"]
