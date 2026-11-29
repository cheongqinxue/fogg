"""Single-use browser extension grants and rotating credentials."""

from __future__ import annotations

from base64 import urlsafe_b64encode
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from secrets import compare_digest, token_urlsafe
from uuid import UUID, uuid4

from psycopg import AsyncConnection

from backend.accounts import SESSION_IDLE_TIMEOUT, _token_hash
from backend.database import get_pool


@dataclass(frozen=True)
class ExtensionSession:
    account_id: str
    access_token: str
    refresh_token: str
    expires_at: datetime


async def _lock_session(conn: AsyncConnection, session_hash: bytes):
    cursor = await conn.execute(
        """
        SELECT account_id, expires_at FROM user_sessions
        WHERE token_hash = %s AND expires_at > clock_timestamp()
        FOR UPDATE
        """,
        (session_hash,),
    )
    return await cursor.fetchone()


async def issue_code(
    web_token: str, client_id: str, redirect_uri: str, code_challenge: str
) -> tuple[str, str] | None:
    code = token_urlsafe(32)
    session_hash = _token_hash(web_token)
    async with get_pool().connection() as conn:
        session = await _lock_session(conn, session_hash)
        if not session:
            return None
        await conn.execute(
            """
            DELETE FROM extension_authorization_codes
            WHERE session_hash = %s AND expires_at <= clock_timestamp()
            """,
            (session_hash,),
        )
        await conn.execute(
            """
            INSERT INTO extension_authorization_codes
                (code_hash, session_hash, client_id, redirect_uri, code_challenge, expires_at)
            VALUES (%s, %s, %s, %s, %s, clock_timestamp() + interval '2 minutes')
            """,
            (_token_hash(code), session_hash, client_id, redirect_uri, code_challenge),
        )
    return code, str(session["account_id"])


async def get_extension_access_account_id(access_token: str, *, connection=None) -> str | None:
    """Resolve an unexpired extension token and extend its active account session."""
    from contextlib import nullcontext

    async with get_pool().connection() if connection is None else nullcontext(connection) as conn:
        cursor = await conn.execute(
            """
            UPDATE user_sessions AS sessions
            SET expires_at = clock_timestamp() + %s
            FROM extension_credentials AS credentials
            WHERE credentials.access_hash = %s
              AND credentials.access_expires_at > clock_timestamp()
              AND credentials.session_hash = sessions.token_hash
              AND sessions.expires_at > clock_timestamp()
            RETURNING sessions.account_id
            """,
            (SESSION_IDLE_TIMEOUT, _token_hash(access_token)),
        )
        row = await cursor.fetchone()
        return str(row["account_id"]) if row else None


async def _issue_credentials(
    conn: AsyncConnection, session_hash: bytes, session, client_id: str, family_id: UUID
) -> ExtensionSession:
    access, refresh = token_urlsafe(32), token_urlsafe(32)
    cursor = await conn.execute(
        """
        INSERT INTO extension_credentials
            (refresh_hash, access_hash, family_id, session_hash, client_id, access_expires_at)
        VALUES (%s, %s, %s, %s, %s, LEAST(clock_timestamp() + %s, %s))
        RETURNING access_expires_at
        """,
        (
            _token_hash(refresh),
            _token_hash(access),
            family_id,
            session_hash,
            client_id,
            timedelta(minutes=15),
            session["expires_at"],
        ),
    )
    row = await cursor.fetchone()
    return ExtensionSession(str(session["account_id"]), access, refresh, row["access_expires_at"])


async def exchange_code(
    client_id: str, redirect_uri: str, code: str, code_verifier: str
) -> ExtensionSession | None:
    challenge = (
        urlsafe_b64encode(sha256(code_verifier.encode("ascii")).digest()).decode().rstrip("=")
    )
    code_hash = _token_hash(code)
    async with get_pool().connection() as conn:
        cursor = await conn.execute(
            """
            SELECT session_hash, code_challenge FROM extension_authorization_codes
            WHERE code_hash = %s AND client_id = %s AND redirect_uri = %s
            """,
            (code_hash, client_id, redirect_uri),
        )
        grant = await cursor.fetchone()
        if not grant or not compare_digest(challenge, grant["code_challenge"]):
            return None
        session_hash = grant["session_hash"]
        session = await _lock_session(conn, session_hash)
        if not session:
            return None
        deleted = await conn.execute(
            """
            DELETE FROM extension_authorization_codes
            WHERE code_hash = %s AND expires_at > clock_timestamp()
            """,
            (code_hash,),
        )
        if deleted.rowcount != 1:
            return None
        return await _issue_credentials(conn, session_hash, session, client_id, uuid4())


async def _credential(conn: AsyncConnection, client_id: str, refresh_hash: bytes):
    cursor = await conn.execute(
        """
        SELECT session_hash, family_id, spent_at FROM extension_credentials
        WHERE refresh_hash = %s AND client_id = %s
        """,
        (refresh_hash, client_id),
    )
    return await cursor.fetchone()


async def rotate_credentials(client_id: str, refresh_token: str) -> ExtensionSession | None:
    refresh_hash = _token_hash(refresh_token)
    async with get_pool().connection() as conn:
        credential = await _credential(conn, client_id, refresh_hash)
        if not credential:
            return None
        session_hash = credential["session_hash"]
        session = await _lock_session(conn, session_hash)
        if not session:
            return None
        credential = await _credential(conn, client_id, refresh_hash)
        if not credential:
            return None
        family_id = credential["family_id"]
        if credential["spent_at"] is not None:
            await conn.execute(
                "DELETE FROM extension_credentials WHERE family_id = %s", (family_id,)
            )
            return None
        await conn.execute(
            "UPDATE extension_credentials SET spent_at = clock_timestamp() WHERE refresh_hash = %s",
            (refresh_hash,),
        )
        return await _issue_credentials(conn, session_hash, session, client_id, family_id)


async def revoke_extension_session(client_id: str, refresh_token: str) -> str | None:
    async with get_pool().connection() as conn:
        credential = await _credential(conn, client_id, _token_hash(refresh_token))
        if not credential:
            return None
        cursor = await conn.execute(
            "DELETE FROM user_sessions WHERE token_hash = %s RETURNING account_id",
            (credential["session_hash"],),
        )
        session = await cursor.fetchone()
        return str(session["account_id"]) if session else None
