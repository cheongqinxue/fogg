"""Replaceable memory search contract; callers never select a search algorithm."""

from typing import Protocol

from master.state import AgentState

from backend.memory._models import MemoryRecall


class MemoryUnavailable(RuntimeError):
    """An adapter cannot recall because its storage or inference service is unavailable."""


class MemoryProtocol(Protocol):
    async def recall(self, state: AgentState) -> MemoryRecall | None:
        """Recall relevant facts from current agent state, or return None.

        Adapters must scope every storage read to the authorized account from
        request credentials. Relevance filtering belongs here, not in the agent.
        Translate operational outages to MemoryUnavailable; never mask auth errors.
        """
        ...
