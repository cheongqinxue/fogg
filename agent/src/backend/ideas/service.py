"""Use-case orchestration for saving account-owned ideas."""

from __future__ import annotations

import logging

from utils.logging_config import log_event

from ._models import Idea, IdeaCapture
from .store import create_idea

logger = logging.getLogger(__name__)


async def save_capture(capture: IdeaCapture) -> tuple[Idea, bool]:
    """Save a capture and schedule its first stage in the same transaction."""
    record, created = await create_idea(capture)
    fields = {
        "idea_id": str(record.idea_id),
        "kind": capture.kind,
        "created": created,
        "status": record.status,
    }
    log_event(
        logger,
        logging.DEBUG,
        "ideas.capture.persisted",
        "Idea capture was persisted to the inbox",
        **fields,
    )
    log_event(
        logger,
        logging.DEBUG,
        "ideas.capture.accepted",
        "Idea capture was accepted",
        **fields,
    )
    return record, created
