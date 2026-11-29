"""Authorized memory boundary and JSON-safe recall serialization."""

from typing import Any

from utils.authorization import authorized_account_id

from backend.memory._models import MemoryRecall
from backend.memory.protocol import Memory


class _UnindexedMemory:
    """No indexed memory yet. Replace this adapter when the memory engine ships."""

    async def recall(self, message: str) -> MemoryRecall | None:
        return None


def get_memory() -> Memory:
    """Composition point for the memory engine; no engine details escape here."""
    return _UnindexedMemory()


async def recall(message: str) -> dict[str, Any] | None:
    """Return a JSON-safe recollection, or None with no inferred fallback.

    Credentials are implicit through ContextVar. The selected engine must enforce
    account scope on its data reads as well. This boundary never writes history.
    """
    await authorized_account_id()
    result = await get_memory().recall(message)
    return result.model_dump(mode="json") if result is not None else None
