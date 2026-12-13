"""Replaceable memory search contract; callers never select a search algorithm."""

from typing import Protocol

from master.state import AgentState

from backend.memory._models import RecallUpdate


class MemoryUnavailable(RuntimeError):
    """An adapter cannot recall because its storage or inference service is unavailable."""


class MemoryProtocol(Protocol):
    async def recall(self, state: AgentState) -> RecallUpdate | None:
        """Return new evidence or checked-link progress from current agent state.

        Adapters must scope every storage read to the authorized account from
        request credentials. Relevance filtering belongs here, not in the agent.
        Translate operational outages to MemoryUnavailable; never mask auth errors.
        """
        ...
