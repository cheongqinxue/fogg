"""Explicit development maintenance authority, separate from user repositories."""

from backend.database import get_pool
from utils.settings import get_settings


async def reset_account_documents(account_id: str) -> tuple[int, int]:
    """Delete layout/transcript rows under the development reset operator's authority."""
    settings = get_settings()
    if settings.fogg_env != "dev" or not settings.agent_dev_reset_enabled:
        raise PermissionError("Development maintenance is disabled")
    async with get_pool().connection() as conn, conn.transaction():
        layout = await conn.execute(
            "DELETE FROM agent_user_layout WHERE account_id = %s", (account_id,)
        )
        transcript = await conn.execute(
            "DELETE FROM agent_chat_messages WHERE account_id = %s", (account_id,)
        )
        return layout.rowcount, transcript.rowcount
