"""Central JSONL logging setup and event helpers for the FOGG service."""

from __future__ import annotations

import json
import logging
import os
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from utils.request_context import request_id_context
from utils.settings import AppSettings, get_settings

AUDIT_LEVEL = 25
logging.addLevelName(AUDIT_LEVEL, "AUDIT")


class JsonLineFormatter(logging.Formatter):
    """Render one structured, privacy-conscious JSON object per record."""

    def __init__(self, *, include_exception_details: bool) -> None:
        super().__init__()
        self.include_exception_details = include_exception_details

    def format(self, record: logging.LogRecord) -> str:
        fields = getattr(record, "fields", {})
        request_id = fields.get("request_id") or request_id_context.get(None)
        operation_id = fields.get("idea_id") or request_id
        entry: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "event": getattr(record, "event", "application.log"),
            "message": record.getMessage(),
            "request_id": request_id,
            "operation_id": operation_id,
            "fields": fields,
        }
        if record.exc_info:
            exc_type, exc_value, _ = record.exc_info
            entry["exception"] = {"type": exc_type.__name__ if exc_type else "Exception"}
            if self.include_exception_details:
                entry["exception"]["message"] = str(exc_value)
                entry["exception"]["stack"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=_json_default)


class PrivateRotatingFileHandler(RotatingFileHandler):
    """Rotating file handler that keeps audit/tool diagnostics owner-readable only."""

    def _open(self):
        stream = super()._open()
        os.chmod(self.baseFilename, 0o600)
        return stream

    def doRollover(self) -> None:
        super().doRollover()
        if os.path.exists(self.baseFilename):
            os.chmod(self.baseFilename, 0o600)


def _json_default(value: Any) -> Any:
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        return model_dump(mode="json")
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def configure_logging(settings: AppSettings | None = None) -> Path:
    """Replace Python/Uvicorn logging with one size-bounded JSONL file."""
    settings = settings or get_settings()
    path = Path(settings.agent_log_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = PrivateRotatingFileHandler(
        path,
        maxBytes=settings.agent_log_max_bytes,
        backupCount=settings.agent_log_backup_count,
        encoding="utf-8",
    )
    handler.setLevel(logging.DEBUG)
    handler.setFormatter(JsonLineFormatter(include_exception_details=settings.fogg_env != "prod"))
    handler._fogg_logging_handler = True  # type: ignore[attr-defined]

    root = logging.getLogger()
    for existing in root.handlers[:]:
        if getattr(existing, "_fogg_logging_handler", False):
            root.removeHandler(existing)
            existing.close()
    root.addHandler(handler)
    root.setLevel(logging.WARNING if settings.fogg_env == "prod" else logging.DEBUG)

    for logger_name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uvicorn_logger = logging.getLogger(logger_name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True
        uvicorn_logger.setLevel(logging.WARNING)

    logging.getLogger("fogg.lifecycle").setLevel(logging.INFO)
    logging.getLogger("fogg.audit").setLevel(AUDIT_LEVEL)
    logging.getLogger("fogg.http").setLevel(
        logging.DEBUG if settings.fogg_env != "prod" else logging.WARNING
    )
    # psycopg's async pool lifecycle (open/close/wait/connection failures) is useful
    # when diagnosing backend startup and connection-pool behavior in development.
    logging.getLogger("psycopg.pool").setLevel(
        logging.DEBUG if settings.fogg_env != "prod" else logging.WARNING
    )
    # Request logging is handled by the safe, query-free FastAPI middleware.
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    return path


def log_event(
    logger: logging.Logger,
    level: int,
    event: str,
    message: str,
    **fields: Any,
) -> None:
    """Write a structured event; callers must pass metadata, never request content."""
    logger.log(level, message, extra={"event": event, "fields": fields})


def audit_event(
    *,
    action: str,
    resource: str,
    outcome: str,
    status_code: int,
    actor_account_id: str | None,
) -> None:
    """Record a backend access decision without request bodies or credentials."""
    log_event(
        logging.getLogger("fogg.audit"),
        AUDIT_LEVEL,
        "security.audit",
        "Backend request audited",
        action=action,
        resource=resource,
        outcome=outcome,
        status_code=status_code,
        actor_account_id=actor_account_id,
    )


def should_audit_request(method: str, route: str, status_code: int) -> bool:
    """Audit all mutations, sensitive account reads, and denied access."""
    if status_code in {401, 403}:
        return True
    if method.upper() not in {"GET", "HEAD", "OPTIONS"}:
        return route != "/v1/health"
    return route in {"/v1/auth/session", "/v1/tools/status"} or route.startswith(
        ("/v1/ideas", "/v1/users/")
    )


__all__ = ["AUDIT_LEVEL", "audit_event", "configure_logging", "log_event", "should_audit_request"]
