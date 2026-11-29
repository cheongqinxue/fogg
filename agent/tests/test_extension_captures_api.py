"""Screenshot uploads authenticate, bound the body, and save to local disk."""

from base64 import b64decode
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest
from api.app import app
from api.routes import extension_captures
from httpx import ASGITransport, AsyncClient

_PNG = b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aWZkAAAAASUVORK5CYII="
)
_PATH = "/v1/extension/captures"
_HEADERS = {"Authorization": "Bearer extension-token", "Content-Type": "image/png"}


@pytest.fixture
async def capture_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    async def lookup(token: str) -> str | None:
        return "verified-account" if token == "extension-token" else None

    monkeypatch.setattr("api.auth.get_extension_access_account_id", lookup)
    monkeypatch.setattr(extension_captures, "_CAPTURE_DIR", tmp_path)
    monkeypatch.setattr(extension_captures, "get_settings", lambda: SimpleNamespace(fogg_env="dev"))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


@pytest.mark.unit
async def test_extension_capture_writes_png(capture_client: AsyncClient, tmp_path: Path) -> None:
    response = await capture_client.post(_PATH, content=_PNG, headers=_HEADERS)
    assert response.status_code == 201
    capture_id = UUID(response.json()["capture_id"])
    files = list(tmp_path.iterdir())
    assert files == [tmp_path / f"{capture_id}.png"]
    assert files[0].read_bytes() == _PNG


@pytest.mark.unit
async def test_extension_capture_rejects_credentials_and_invalid_uploads(
    capture_client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    denied = await capture_client.post(_PATH, content=_PNG, headers={"Content-Type": "image/png"})
    assert denied.status_code == 401
    invalid_type = await capture_client.post(
        _PATH, content=_PNG, headers={**_HEADERS, "Content-Type": "text/html"}
    )
    assert invalid_type.status_code == 415
    malformed = await capture_client.post(_PATH, content=b"not a png", headers=_HEADERS)
    assert malformed.status_code == 400

    monkeypatch.setattr(extension_captures, "_MAX_CAPTURE_BYTES", len(_PNG) - 1)

    async def chunks():
        yield _PNG[:40]
        yield _PNG[40:]

    oversized = await capture_client.post(_PATH, content=chunks(), headers=_HEADERS)
    assert oversized.status_code == 413
    assert not list(tmp_path.iterdir())
