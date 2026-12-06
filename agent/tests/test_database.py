"""Postgres baseline bootstrap and profile persistence."""

from __future__ import annotations

import asyncio
from base64 import urlsafe_b64encode
from datetime import date
from hashlib import sha256
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from backend.accounts import login_external_account, seed_debug_account
from backend.database import get_pool, init_database, shutdown_database
from backend.migrate import migrate_database
from backend.profiles import (
    BioDetails,
    ImmigrationDetails,
    get_profile,
    save_bio_details,
    save_immigration_status,
)
from psycopg import AsyncConnection
from psycopg.errors import CheckViolation, ForeignKeyViolation


@pytest.mark.integration
async def test_web_and_extension_share_persistent_session(
    isolated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from httpx import ASGITransport, AsyncClient

    origin = "http://127.0.0.1:8081"
    redirect = "https://aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.chromiumapp.org/fogg-auth"
    monkeypatch.setenv("AGENT_DATABASE_URL", isolated_database_url)
    monkeypatch.setenv("FOGG_ENV", "dev")
    monkeypatch.setenv("IDENTITY_BACKEND", "password")
    monkeypatch.setenv("FOGG_WEB_AUTH_ORIGIN", origin)
    monkeypatch.setenv("FOGG_EXTENSION_AUTH_CALLBACKS", f'{{"fogg-chrome":"{redirect}"}}')
    from api.app import app

    await init_database()
    try:
        await seed_debug_account()
        async with AsyncClient(transport=ASGITransport(app=app), base_url=origin) as client:
            client_id = "fogg-chrome"
            headers = {"Origin": origin}
            verifier = "v" * 43
            challenge = urlsafe_b64encode(sha256(verifier.encode()).digest()).decode().rstrip("=")
            body = {
                "client_id": client_id,
                "redirect_uri": redirect,
                "state": "s" * 43,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
            prefix = "/v1/auth/extension"
            assert (
                await client.post(f"{prefix}/authorize", json=body, headers=headers)
            ).status_code == 401
            login = await client.post(
                "/v1/auth/login",
                headers=headers,
                json={"email": "user@fogg.com", "password": "password"},
            )
            assert login.status_code == 200
            assert set(login.json()) == {"account_id"}
            assert "HttpOnly" in login.headers["set-cookie"]
            assert "Max-Age" in login.headers["set-cookie"]
            assert (
                await client.delete("/v1/auth/session", headers={"Origin": "https://other.example"})
            ).status_code == 403
            assert (
                await client.post(
                    f"{prefix}/authorize",
                    headers=headers,
                    json={**body, "redirect_uri": "https://other.example/"},
                )
            ).status_code == 400
            authorization = await client.post(f"{prefix}/authorize", headers=headers, json=body)
            params = parse_qs(urlsplit(authorization.json()["redirect_url"]).query)
            assert params["state"] == [body["state"]]
            grant = {
                "grant_type": "authorization_code",
                "client_id": client_id,
                "redirect_uri": redirect,
                "code": params["code"][0],
                "code_verifier": verifier,
            }
            bad = await client.post(f"{prefix}/token", json={**grant, "code_verifier": "w" * 43})
            assert bad.json() == {"error": "invalid_grant"}
            exchanged = await client.post(f"{prefix}/token", json=grant)
            assert exchanged.status_code == 200
            assert exchanged.json()["account_id"] == login.json()["account_id"]
            assert (await client.post(f"{prefix}/token", json=grant)).status_code == 400
            idea_capture = {
                "capture_id": str(uuid4()),
                "kind": "image",
                "source_url": "https://images.example/photo.jpg",
                "media_url": "https://images.example/photo.jpg",
                "page_url": "https://travel.example/article",
                "page_context_html": "<figure><img alt='Lake'><figcaption>Lake view</figcaption></figure>",
            }
            saved_idea = await client.post(
                "/v1/ideas",
                headers={"Authorization": f"Bearer {exchanged.json()['access_token']}"},
                json=idea_capture,
            )
            assert saved_idea.status_code == 201
            assert saved_idea.json()["idea"]["status"] == "quarantined"
            assert "page_context_html" not in saved_idea.json()["idea"]
            for path, request_headers in [
                (
                    "/v1/extension/chat/messages",
                    {"Authorization": f"Bearer {exchanged.json()['access_token']}"},
                ),
                (f"/v1/users/{login.json()['account_id']}/messages", {}),
            ]:
                history = await client.get(path, headers=request_headers)
                assert history.status_code == 200
                messages = history.json()["messages"]
                assert len(messages) == 1
                notification = messages[0]["message"]["data"]["additional_kwargs"]
                assert notification["lc_source"] == "idea_ingestion"
                assert notification["lc_data"]["idea_id"] == saved_idea.json()["idea"]["idea_id"]

            ideas = await client.get("/v1/ideas")
            assert ideas.status_code == 200
            assert ideas.json()["items"][0]["idea_id"] == saved_idea.json()["idea"]["idea_id"]
            refresh = {
                "grant_type": "refresh_token",
                "client_id": client_id,
                "refresh_token": exchanged.json()["refresh_token"],
            }
            async with get_pool().connection() as conn:
                cursor = await conn.execute(
                    "UPDATE user_sessions SET expires_at = now() + interval '1 hour' "
                    "RETURNING expires_at"
                )
                idle_deadline = (await cursor.fetchone())["expires_at"]
            renewed = await client.post(f"{prefix}/token", json=refresh)
            assert renewed.status_code == 200
            assert renewed.json()["refresh_token"] != refresh["refresh_token"]
            assert (await client.get("/v1/auth/session")).status_code == 200
            async with get_pool().connection() as conn:
                cursor = await conn.execute("SELECT expires_at FROM user_sessions")
                assert (await cursor.fetchone())["expires_at"] == idle_deadline
            signed_out = await client.post(
                f"{prefix}/logout",
                json={k: v for k, v in refresh.items() if k != "grant_type"},
            )
            assert signed_out.status_code == 204
            assert (await client.get("/v1/auth/session")).status_code == 401
            refresh["refresh_token"] = renewed.json()["refresh_token"]
            assert (await client.post(f"{prefix}/token", json=refresh)).status_code == 400
    finally:
        await shutdown_database()


@pytest.mark.integration
async def test_bootstrap_and_profile_persistence(
    authenticated_storage_session, isolated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = isolated_database_url
    with pytest.raises(RuntimeError, match="uninitialized"):
        await migrate_database(url, apply=False)
    await asyncio.gather(migrate_database(url), migrate_database(url))
    await migrate_database(url, apply=False)

    monkeypatch.setenv("AGENT_DATABASE_URL", url)
    monkeypatch.setenv("FOGG_ENV", "test")
    await init_database()
    try:
        async with get_pool().connection() as conn:
            versions = await conn.execute("SELECT name FROM fogg_schema_migrations ORDER BY name")
            assert await versions.fetchall() == [{"name": "0001_baseline.sql"}]
            layout = await conn.execute(
                "SELECT account_id FROM agent_user_layout WHERE account_id = 'first'"
            )
            assert await layout.fetchall() == []
        with pytest.raises(PermissionError):
            await get_profile()
        async with get_pool().connection() as conn:
            cursor = await conn.execute("INSERT INTO users DEFAULT VALUES RETURNING account_id")
            account_id = (await cursor.fetchone())["account_id"]
            cursor = await conn.execute("INSERT INTO users DEFAULT VALUES RETURNING account_id")
            second_account_id = (await cursor.fetchone())["account_id"]
        await authenticated_storage_session(account_id)
        empty = await get_profile()
        assert empty is not None
        assert empty.account_id == account_id
        assert empty.bio == BioDetails()
        assert empty.immigration_statuses == []
        assert empty.preference_summary is None
        assert empty.trip_summary is None

        bio = BioDetails(
            name="Alex", home_formatted_address="Example address", home_country_code="SG"
        )
        assert await save_bio_details(bio)
        citizenship = ImmigrationDetails(country_code="SG", kind="citizenship")
        visa = ImmigrationDetails(country_code="JP", kind="visa", valid_until=date(2030, 1, 1))
        status_id = await save_immigration_status(citizenship)
        assert status_id is not None
        assert await save_immigration_status(visa) is not None
        await authenticated_storage_session(second_account_id)
        assert await get_profile() is not None
        assert await save_immigration_status(visa, status_id=status_id) is None

        await authenticated_storage_session(account_id)
        profile = await get_profile()
        assert profile is not None
        assert profile.bio == bio
        assert {status.kind for status in profile.immigration_statuses} == {"citizenship", "visa"}
        corrected = citizenship.model_copy(update={"label": "Confirmed by user"})
        assert await save_immigration_status(corrected, status_id=status_id) == status_id

        invalid = visa.model_copy(update={"valid_from": date(2031, 1, 1)})
        with pytest.raises(CheckViolation):
            await save_immigration_status(invalid)

        async with get_pool().connection() as conn:
            await conn.execute(
                "INSERT INTO user_summaries (account_id, preference_summary) VALUES (%s, %s)",
                (account_id, "Prefers rail"),
            )
        profile = await get_profile()
        assert profile is not None
        assert profile.preference_summary == "Prefers rail"
    finally:
        await shutdown_database()


@pytest.mark.integration
async def test_baseline_bootstrap_requires_postgres_extensions_and_queues(
    isolated_database_url: str,
) -> None:
    """Verify the project Postgres service can apply extensions and PGMQ queues in baseline."""
    await migrate_database(isolated_database_url)

    async with await AsyncConnection.connect(isolated_database_url) as conn:
        cursor = await conn.execute(
            "SELECT extname FROM pg_extension WHERE extname = ANY(%s)",
            (["pgmq", "postgis", "vector"],),
        )
        installed = {row[0] for row in await cursor.fetchall()}
        assert installed == {"pgmq", "postgis", "vector"}

        cursor = await conn.execute(
            "SELECT to_regclass('pgmq.q_ideas_ingestion'), " "to_regclass('pgmq.q_memory_indexing')"
        )
        idea_queue, memory_queue = await cursor.fetchone()
        assert idea_queue is not None
        assert memory_queue is not None


@pytest.mark.integration
async def test_itinerary_snapshot_belongs_to_trip(isolated_database_url: str) -> None:
    await migrate_database(isolated_database_url)
    async with await AsyncConnection.connect(isolated_database_url) as conn:
        cursor = await conn.execute("INSERT INTO users DEFAULT VALUES RETURNING account_id")
        (account_id,) = await cursor.fetchone()
        cursor = await conn.execute(
            "INSERT INTO trips (account_id, name) VALUES (%s, 'Nagano'), (%s, 'Busan') "
            "RETURNING trip_id, status",
            (account_id, account_id),
        )
        (trip_id, status), (other_trip_id, _) = await cursor.fetchall()
        assert status == "draft"
        cursor = await conn.execute(
            "INSERT INTO itinerary_versions (trip_id, version_number) VALUES (%s, 1) "
            "RETURNING itinerary_version_id",
            (trip_id,),
        )
        (version_id,) = await cursor.fetchone()
        await conn.execute(
            "INSERT INTO itinerary_version_steps VALUES (%s, 1, 'home', '{\"name\": \"Home\"}')",
            (version_id,),
        )
        with pytest.raises(ForeignKeyViolation):
            async with conn.transaction():
                await conn.execute(
                    "UPDATE trips SET head_itinerary_version_id = %s WHERE trip_id = %s",
                    (version_id, other_trip_id),
                )
        await conn.execute(
            "UPDATE trips SET head_itinerary_version_id = %s WHERE trip_id = %s",
            (version_id, trip_id),
        )
        await conn.execute("DELETE FROM trips WHERE trip_id = %s", (trip_id,))
        cursor = await conn.execute("SELECT count(*) FROM itinerary_version_steps")
        assert await cursor.fetchone() == (0,)


@pytest.mark.integration
async def test_debug_account_seed(
    isolated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from httpx import ASGITransport, AsyncClient
    from utils.settings import reset_settings_for_tests

    monkeypatch.setenv("AGENT_DATABASE_URL", isolated_database_url)
    monkeypatch.setenv("FOGG_ENV", "test")
    monkeypatch.setenv("IDENTITY_BACKEND", "password")
    from api.app import app

    await init_database()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            credentials = {"email": "user@fogg.com", "password": "password"}
            await seed_debug_account()
            assert (await client.post("/v1/auth/login", json=credentials)).status_code == 401

            monkeypatch.setenv("FOGG_ENV", "dev")
            reset_settings_for_tests()
            await asyncio.gather(seed_debug_account(), seed_debug_account())
            async with get_pool().connection() as conn:
                cursor = await conn.execute("SELECT count(*) AS total FROM users")
                assert (await cursor.fetchone())["total"] == 1
                cursor = await conn.execute("SELECT count(*) AS total FROM user_sessions")
                assert (await cursor.fetchone())["total"] == 0
            response = await client.post("/v1/auth/login", json=credentials)
            assert response.status_code == 200
    finally:
        await shutdown_database()


@pytest.mark.integration
async def test_password_registration_login_and_session_isolation(
    isolated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from api.app import app
    from httpx import ASGITransport, AsyncClient

    monkeypatch.setenv("AGENT_DATABASE_URL", isolated_database_url)
    monkeypatch.setenv("FOGG_ENV", "test")
    monkeypatch.setenv("IDENTITY_BACKEND", "password")
    registration = {
        "email": "Alex@Example.test",
        "password": "a local test passphrase",
        "name": "  Alex  ",
        "home_formatted_address": "Example address",
        "home_country_code": "sg",
        "immigration_statuses": [
            {"country_code": "sg", "kind": "citizenship"},
            {"country_code": "jp", "kind": "permanent_resident"},
        ],
    }
    await init_database()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.get("/v1/auth/session")).status_code == 401
            invalid = await client.post(
                "/v1/auth/register", json={**registration, "password": "short"}
            )
            assert invalid.status_code == 422
            assert "short" not in invalid.text

            response = await client.post("/v1/auth/register", json=registration)
            assert response.status_code == 201, response.text
            assert response.headers["Cache-Control"] == "no-store"
            session = response.json()
            account_id = session["account_id"]
            token = session["access_token"]
            headers = {"Authorization": f"Bearer {token}"}
            assert (await client.get("/v1/auth/session", headers=headers)).json() == {
                "account_id": account_id
            }
            assert (
                await client.get(f"/v1/users/{account_id}/messages", headers=headers)
            ).status_code == 200
            assert (
                await client.get("/v1/users/someone-else/messages", headers=headers)
            ).status_code == 403

            duplicate = await client.post("/v1/auth/register", json=registration)
            assert duplicate.status_code == 409
            async with get_pool().connection() as conn:
                users = await conn.execute(
                    "SELECT count(*) AS n FROM users WHERE legacy_subject IS NULL"
                )
                assert (await users.fetchone())["n"] == 1
                secrets = await conn.execute(
                    "SELECT email, password_hash FROM user_password_credentials"
                )
                stored = await secrets.fetchone()
                assert stored["email"] == "alex@example.test"
                assert stored["password_hash"] != registration["password"].encode()
                session_rows = await conn.execute("SELECT token_hash FROM user_sessions")
                assert (await session_rows.fetchone())["token_hash"] != token.encode()

            from utils.authorization import RequestCredentials, request_credentials

            auth_context_token = request_credentials.set(RequestCredentials(f"Bearer {token}"))
            try:
                profile = await get_profile()
            finally:
                request_credentials.reset(auth_context_token)
            assert profile is not None
            assert profile.bio.name == "Alex"
            assert profile.bio.gender is None
            assert profile.bio.home_country_code == "SG"
            assert {(entry.country_code, entry.kind) for entry in profile.immigration_statuses} == {
                ("SG", "citizenship"),
                ("JP", "permanent_resident"),
            }

            login = {"email": "alex@example.test", "password": registration["password"]}
            wrong = await client.post("/v1/auth/login", json={**login, "password": "incorrect"})
            assert wrong.status_code == 401
            second = await client.post("/v1/auth/login", json=login)
            assert second.status_code == 200
            assert second.json()["account_id"] == account_id
            assert second.json()["access_token"] != token
            assert (await client.delete("/v1/auth/session", headers=headers)).status_code == 204
            assert (await client.get("/v1/auth/session", headers=headers)).status_code == 401

            # Expiration invalidates a session even if the logout endpoint was never called.
            async with get_pool().connection() as conn:
                await conn.execute(
                    "UPDATE user_sessions SET expires_at = now() - interval '1 second'"
                )
            expired = {"Authorization": f"Bearer {second.json()['access_token']}"}
            assert (await client.get("/v1/auth/session", headers=expired)).status_code == 401

            issuer = "https://issuer.example"
            same_identity = await asyncio.gather(
                login_external_account(issuer, "shared-subject"),
                login_external_account(issuer, "shared-subject"),
            )
            assert same_identity[0].account_id == same_identity[1].account_id
            assert same_identity[0].access_token != same_identity[1].access_token
            assert same_identity[0].account_id != account_id
            other_identity = await login_external_account(
                "https://other-issuer.example", "shared-subject"
            )
            assert other_identity.account_id != same_identity[0].account_id
    finally:
        await shutdown_database()


@pytest.mark.integration
async def test_ideas_inbox_and_postgres_queue_lifecycle(
    authenticated_storage_session, isolated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import AsyncMock

    from backend.ideas import (
        CheckResult,
        IdeaCapture,
        IdeaEnrichment,
        IdeasWorker,
        get_idea,
        save_capture,
    )

    monkeypatch.setattr(
        "backend.ideas.worker.check_capture",
        AsyncMock(return_value=CheckResult("Lake view", {"page_context_available": True})),
    )
    enrich = AsyncMock(return_value=IdeaEnrichment(caption="A lake", confidence=0.8))
    monkeypatch.setattr("backend.ideas.worker.enrich_capture", enrich)

    await migrate_database(isolated_database_url)
    monkeypatch.setenv("AGENT_DATABASE_URL", isolated_database_url)
    monkeypatch.setenv("FOGG_ENV", "test")
    await init_database()
    try:
        async with get_pool().connection() as conn:
            cursor = await conn.execute("INSERT INTO users DEFAULT VALUES RETURNING account_id")
            account_id = str((await cursor.fetchone())["account_id"])
        await authenticated_storage_session(account_id)
        capture = IdeaCapture(
            capture_id=uuid4(),
            kind="image",
            source_url="https://media.example/photo.jpg",
            media_url="https://media.example/photo.jpg",
            page_url="https://travel.example/article",
            page_context_html="<figure><img alt='Lake'><figcaption>Lake view</figcaption></figure>",
        )
        row, created = await save_capture(capture)
        assert created is True
        assert row.status == "quarantined"
        assert row.model_dump(mode="json")["enrichment_result"] == {}

        worker = IdeasWorker()
        assert await worker.process_one()
        enrich.assert_not_awaited()
        checked = await get_idea(row.idea_id)
        assert checked.status == "pending_enrichment"
        assert checked.source_context == "Lake view"
        assert await worker.process_one()
        assert not await worker.process_one()
        final = await get_idea(row.idea_id)
        assert final is not None
        assert final.status == "ready"
        assert final.enrichment_result.caption == "A lake"
    finally:
        await shutdown_database()


@pytest.mark.integration
async def test_google_exchange_issues_and_revokes_normal_session(
    isolated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from api.app import app
    from httpx import ASGITransport, AsyncClient
    from utils import identity

    monkeypatch.setenv("AGENT_DATABASE_URL", isolated_database_url)
    monkeypatch.setenv("FOGG_ENV", "prod")
    monkeypatch.setenv("IDENTITY_BACKEND", "google")
    monkeypatch.setenv("IDENTITY_PROJECT_ID", "fogg-test-project")
    verification_calls: list[tuple[str, str]] = []

    def verify(token: str, project_id: str) -> str | None:
        verification_calls.append((token, project_id))
        return "verified-subject" if token == "provider-id-token" else None

    monkeypatch.setattr(identity, "_verify_google_identity_token", verify)
    await migrate_database(isolated_database_url)
    await init_database()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            provider_headers = {"Authorization": "Bearer provider-id-token"}
            assert (
                await client.get("/v1/auth/session", headers=provider_headers)
            ).status_code == 401
            assert not verification_calls

            response = await client.post("/v1/auth/google", json={"id_token": "provider-id-token"})
            assert response.status_code == 200
            assert response.headers["Cache-Control"] == "no-store"
            session = response.json()
            assert session["access_token"] != "provider-id-token"
            assert verification_calls == [("provider-id-token", "fogg-test-project")]

            session_headers = {"Authorization": f"Bearer {session['access_token']}"}
            verified = await client.get("/v1/auth/session", headers=session_headers)
            assert verified.json() == {"account_id": session["account_id"]}
            response = await client.get(
                f"/v1/users/{session['account_id']}/messages", headers=session_headers
            )
            assert response.status_code == 200
            assert len(verification_calls) == 1

            assert (
                await client.delete("/v1/auth/session", headers=session_headers)
            ).status_code == 204
            assert (
                await client.get("/v1/auth/session", headers=session_headers)
            ).status_code == 401
            invalid = await client.post("/v1/auth/google", json={"id_token": "invalid"})
            assert invalid.status_code == 401
    finally:
        await shutdown_database()
