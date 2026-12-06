"""HTTP contract tests for the Ideas inbox without Postgres or external requests."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from api.app import app
from api.auth import authenticated_extension_account_id
from httpx import ASGITransport, AsyncClient


@pytest.mark.asyncio
async def test_extension_capture_is_idempotent_and_account_scoped(monkeypatch) -> None:
    from api.routes import ideas as ideas_routes
    from backend.ideas import Idea

    now = datetime.now(UTC)
    capture_id = uuid4()
    row = Idea.model_validate(
        {
            "idea_id": uuid4(),
            "account_id": uuid4(),
            "capture_id": capture_id,
            "capture": {
                "capture_id": str(capture_id),
                "kind": "image",
                "source_url": "https://images.example/food.jpg",
                "media_url": "https://images.example/food.jpg",
                "page_url": "https://blog.example/food",
                "page_title": "Local food",
                "metadata": {"alt": "A supper dish"},
                "page_context_html": "<p>Article context</p>",
            },
            "status": "quarantined",
            "source_context": None,
            "check_result": {},
            "failure_reason": None,
            "enrichment_result": {},
            "created_at": now,
            "updated_at": now,
        }
    )
    calls = 0

    async def create(capture):
        nonlocal calls
        calls += 1
        assert capture.capture_id == capture_id
        return row, calls == 1

    monkeypatch.setattr(ideas_routes, "save_capture", create)
    app.dependency_overrides[authenticated_extension_account_id] = lambda: "verified-account"
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            payload = {
                "capture_id": str(capture_id),
                "kind": "image",
                "source_url": "https://images.example/food.jpg",
                "media_url": "https://images.example/food.jpg",
                "page_url": "https://blog.example/food",
                "page_title": "Local food",
                "metadata": {"alt": "A supper dish"},
                "page_context_html": "<p>Article context</p>",
                "account_id": "attacker-supplied-account-is-rejected",
            }
            first = await client.post(
                "/v1/ideas", json={k: v for k, v in payload.items() if k != "account_id"}
            )
            second = await client.post(
                "/v1/ideas", json={k: v for k, v in payload.items() if k != "account_id"}
            )
            forged = await client.post("/v1/ideas", json=payload)

        assert first.status_code == 201
        assert first.json()["created"] is True
        assert first.json()["idea"]["status"] == "quarantined"
        assert second.status_code == 200
        assert second.json()["created"] is False
        assert forged.status_code == 422
        assert "Article context" not in forged.text
        assert calls == 2
    finally:
        app.dependency_overrides.pop(authenticated_extension_account_id, None)


@pytest.mark.asyncio
async def test_capture_with_missing_video_reference_reaches_the_inbox(monkeypatch) -> None:
    from api.routes import ideas as ideas_routes
    from backend.ideas import Idea

    now = datetime.now(UTC)
    capture_id = uuid4()
    row = Idea.model_validate(
        {
            "idea_id": uuid4(),
            "account_id": uuid4(),
            "capture_id": capture_id,
            "capture": {
                "capture_id": str(capture_id),
                "kind": "video",
                "source_url": "https://video.example/watch?v=1",
                "media_url": None,
                "page_url": "https://video.example/watch?v=1",
                "page_title": None,
                "metadata": {},
                "page_context_html": "<h1>Video</h1>",
            },
            "status": "quarantined",
            "source_context": None,
            "check_result": {},
            "failure_reason": None,
            "enrichment_result": {},
            "created_at": now,
            "updated_at": now,
        }
    )

    async def save(_capture):
        return row, True

    monkeypatch.setattr(ideas_routes, "save_capture", save)
    app.dependency_overrides[authenticated_extension_account_id] = lambda: "verified-account"
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(
                "/v1/ideas",
                json={
                    "capture_id": str(capture_id),
                    "kind": "video",
                    "source_url": "https://video.example/watch?v=1",
                    "page_url": "https://video.example/watch?v=1",
                    "page_context_html": "<h1>Video</h1>",
                },
            )
        assert response.status_code == 201
        assert response.json()["idea"]["status"] == "quarantined"
    finally:
        app.dependency_overrides.pop(authenticated_extension_account_id, None)


@pytest.mark.asyncio
async def test_missing_page_context_is_saved_for_gate_failure(monkeypatch) -> None:
    from api.routes import ideas as ideas_routes
    from backend.ideas import Idea

    now = datetime.now(UTC)
    capture_id = uuid4()
    row = Idea.model_validate(
        {
            "idea_id": uuid4(),
            "account_id": uuid4(),
            "capture_id": capture_id,
            "capture": {
                "capture_id": str(capture_id),
                "kind": "page",
                "source_url": "https://travel.example/article",
                "media_url": None,
                "page_url": "https://travel.example/article",
                "page_title": "A destination",
                "metadata": {},
                "page_context_html": None,
            },
            "status": "quarantined",
            "source_context": None,
            "check_result": {},
            "failure_reason": None,
            "enrichment_result": {},
            "created_at": now,
            "updated_at": now,
        }
    )

    async def save(_capture):
        return row, True

    monkeypatch.setattr(ideas_routes, "save_capture", save)
    app.dependency_overrides[authenticated_extension_account_id] = lambda: "verified-account"
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(
                "/v1/ideas",
                json={
                    "capture_id": str(capture_id),
                    "kind": "page",
                    "source_url": "https://travel.example/article",
                    "page_url": "https://travel.example/article",
                },
            )
        assert response.status_code == 201
        assert response.json()["idea"]["status"] == "quarantined"
    finally:
        app.dependency_overrides.pop(authenticated_extension_account_id, None)
