"""Save browser screenshots for the local capture proof of concept."""

import asyncio
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from utils.settings import get_settings

from api.auth import authenticated_extension_account_id

router = APIRouter(prefix="/extension/captures", tags=["extension-captures"])

_CAPTURE_DIR = Path(".data/captures")
_MAX_CAPTURE_BYTES = 10 * 1024 * 1024
_PNG_HEADER = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
_PNG_END = b"\x00\x00\x00\x00IEND\xaeB`\x82"


class CaptureReceipt(BaseModel):
    capture_id: UUID


def _save_capture(capture_id: UUID, image: bytearray) -> None:
    _CAPTURE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=_CAPTURE_DIR, delete=False) as temporary:
        temporary_path = Path(temporary.name)
        try:
            temporary.write(image)
            temporary.close()
            temporary_path.rename(_CAPTURE_DIR / f"{capture_id}.png")
        finally:
            temporary_path.unlink(missing_ok=True)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=CaptureReceipt,
    dependencies=[Depends(authenticated_extension_account_id)],
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"image/png": {"schema": {"type": "string", "format": "binary"}}},
        },
    },
)
async def post_extension_capture(request: Request) -> CaptureReceipt:
    """Write a bounded PNG upload to local storage without invoking the agent."""
    if get_settings().fogg_env == "prod":
        raise HTTPException(status_code=404, detail="Browser capture is available in development")
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type != "image/png":
        raise HTTPException(status_code=415, detail="Expected an image/png body")

    image = bytearray()
    async for chunk in request.stream():
        if len(image) + len(chunk) > _MAX_CAPTURE_BYTES:
            raise HTTPException(status_code=413, detail="Capture must be at most 10 MiB")
        image.extend(chunk)
    if not image.startswith(_PNG_HEADER) or not image.endswith(_PNG_END):
        raise HTTPException(status_code=400, detail="Expected a PNG image")

    capture_id = uuid4()
    await asyncio.to_thread(_save_capture, capture_id, image)
    return CaptureReceipt(capture_id=capture_id)


__all__ = ["router"]
