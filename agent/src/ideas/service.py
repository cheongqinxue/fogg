"""Use-case orchestration for saving account-owned ideas."""

from __future__ import annotations

import logging
from typing import Any

from backend.ideas import create_idea
from utils.logging_config import log_event

from ideas.queue.factory import get_ideas_queue
from ideas._models import IdeaCapture

logger = logging.getLogger(__name__)


async def save_capture(account_id: str, capture: IdeaCapture) -> tuple[dict[str, Any], bool]:
    """Persist a capture first, then ensure its first queue stage is scheduled."""
    record, created = await create_idea(
        account_id, capture.capture_id, capture.model_dump(mode="json")
    )
    fields = {
        "idea_id": str(record["idea_id"]),
        "kind": capture.kind,
        "created": created,
        "status": record["status"],
    }
    log_event(
        logger,
        logging.DEBUG,
        "ideas.capture.persisted",
        "Idea capture was persisted to the inbox",
        **fields,
    )
    queue = get_ideas_queue()
    stage = None
    if record["status"] == "quarantined":
        stage = "check"
    elif record["status"] == "pending_enrichment":
        stage = "enrich"
    if stage is not None:
        try:
            await queue.enqueue_if_missing(record["idea_id"], stage)
        except Exception as exc:
            log_event(
                logger,
                logging.ERROR,
                "ideas.queue.enqueue_failed",
                "Idea was stored but ETL work could not be enqueued",
                idea_id=str(record["idea_id"]),
                stage=stage,
                error_type=type(exc).__name__,
            )
            raise
        log_event(
            logger,
            logging.DEBUG,
            "ideas.job.enqueued",
            "Idea ETL work was enqueued",
            idea_id=str(record["idea_id"]),
            stage=stage,
        )
    log_event(
        logger,
        logging.DEBUG,
        "ideas.capture.accepted",
        "Idea capture was accepted",
        **fields,
    )
    return record, created
