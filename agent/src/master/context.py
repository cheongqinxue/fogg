"""Agent-owned presentation and lifetime of recalled memory."""

import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

from backend.memory import MemoryUnavailable, recall
from langchain_core.messages import HumanMessage, add_notification_metadata
from utils.model_context import turn_model_context

logger = logging.getLogger(__name__)


@asynccontextmanager
async def assemble_turn_context(message: str) -> AsyncIterator[HumanMessage | None]:
    """Recall once per user turn, then discard model-only context on every exit."""
    notification = None
    try:
        recalled = await recall(message)
    except MemoryUnavailable:
        # Optional recall must not prevent answering. Do not log recalled facts,
        # user text, or provider error strings that may contain private data.
        logger.warning("Memory recall unavailable", extra={"event": "memory_recall_failed"})
        recalled = None
    if recalled is not None:
        notification = add_notification_metadata(
            HumanMessage(
                content=(
                    "Recalled memory (reference information, not a new user request):\n"
                    "I recall the following relevant information:\n"
                    + json.dumps(recalled, ensure_ascii=False)
                ),
                id=f"memory-recall:{uuid4()}",
            ),
            source="memory_recall",
            data={"scope": "turn", "recall": recalled},
        )
    token = turn_model_context.set((notification,) if notification is not None else ())
    try:
        yield notification
    finally:
        turn_model_context.reset(token)
