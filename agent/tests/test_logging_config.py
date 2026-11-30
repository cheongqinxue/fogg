"""Tests for centralized JSONL logging and the bounded local log volume."""

from __future__ import annotations

import json
import logging

from utils.logging_config import AUDIT_LEVEL, audit_event, configure_logging, log_event
from utils.settings import AppSettings


def _restore_logging(root: logging.Logger, level: int) -> None:
    for handler in root.handlers[:]:
        if getattr(handler, "_fogg_logging_handler", False):
            root.removeHandler(handler)
            handler.close()
    root.setLevel(level)


def test_prod_logs_service_info_audit_and_warning_but_not_debug(tmp_path) -> None:
    root = logging.getLogger()
    previous_level = root.level
    path = tmp_path / "logs" / "agent.jsonl"
    settings = AppSettings(
        fogg_env="prod",
        agent_log_path=str(path),
        agent_log_max_bytes=4096,
        agent_log_backup_count=1,
    )
    try:
        configure_logging(settings)
        log_event(logging.getLogger("fogg.lifecycle"), logging.INFO, "service.ready", "ready")
        audit_event(
            action="POST",
            resource="/v1/ideas",
            outcome="success",
            status_code=201,
            actor_account_id="account-123",
        )
        log_event(logging.getLogger("fogg.application"), logging.DEBUG, "hidden", "hidden")
        log_event(logging.getLogger("fogg.application"), logging.WARNING, "visible", "warning")
    finally:
        _restore_logging(root, previous_level)

    records = [json.loads(line) for line in path.read_text().splitlines()]
    assert [record["event"] for record in records] == [
        "service.ready",
        "security.audit",
        "visible",
    ]
    assert records[1]["level"] == "audit"
    assert records[1]["fields"]["actor_account_id"] == "account-123"


def test_rotating_jsonl_log_keeps_only_configured_file_count(tmp_path) -> None:
    root = logging.getLogger()
    previous_level = root.level
    path = tmp_path / "agent.jsonl"
    settings = AppSettings(
        fogg_env="dev",
        agent_log_path=str(path),
        agent_log_max_bytes=500,
        agent_log_backup_count=2,
    )
    try:
        configure_logging(settings)
        logger = logging.getLogger("fogg.test")
        for sequence in range(12):
            log_event(
                logger,
                logging.DEBUG,
                "test.line",
                "test rotation",
                sequence=sequence,
                padding="x" * 160,
            )
    finally:
        _restore_logging(root, previous_level)

    files = [tmp_path / "agent.jsonl", tmp_path / "agent.jsonl.1", tmp_path / "agent.jsonl.2"]
    present = [item for item in files if item.exists()]
    assert len(present) == 3
    assert sum(item.stat().st_size for item in present) <= 3 * 500
    for item in present:
        for line in item.read_text().splitlines():
            assert json.loads(line)["event"] == "test.line"


def test_request_audit_scope_covers_writes_sensitive_reads_and_denials() -> None:
    from utils.logging_config import should_audit_request

    assert should_audit_request("POST", "/v1/users/{account_id}/chat/stream", 200)
    assert should_audit_request("GET", "/v1/ideas/{idea_id}", 200)
    assert should_audit_request("GET", "/v1/health", 403)
    assert not should_audit_request("GET", "/v1/health", 200)
    assert not should_audit_request("GET", "/v1/other/public", 200)


def test_audit_level_is_distinct_from_info() -> None:
    assert AUDIT_LEVEL > logging.INFO
    assert logging.getLevelName(AUDIT_LEVEL) == "AUDIT"


def test_psycopg_pool_debug_is_enabled_only_outside_production(tmp_path) -> None:
    root = logging.getLogger()
    previous_level = root.level
    pool_logger = logging.getLogger("psycopg.pool")
    previous_pool_level = pool_logger.level
    try:
        configure_logging(
            AppSettings(
                fogg_env="dev",
                agent_log_path=str(tmp_path / "dev.jsonl"),
            )
        )
        assert pool_logger.level == logging.DEBUG

        configure_logging(
            AppSettings(
                fogg_env="prod",
                agent_log_path=str(tmp_path / "prod.jsonl"),
            )
        )
        assert pool_logger.level == logging.WARNING
    finally:
        _restore_logging(root, previous_level)
        pool_logger.setLevel(previous_pool_level)
