"""Tests for JSONL tool-call debugging records."""

from __future__ import annotations

import logging

import pytest
from utils.request_context import request_account_id
from utils.tools import capture_tool_io


@pytest.mark.asyncio
async def test_capture_tool_io_emits_metadata_only_to_central_logger(caplog):
    @capture_tool_io
    async def sample_tool(query: str, limit: int = 2) -> dict[str, object]:
        return {"query": query, "items": list(range(limit))}

    token = request_account_id.set("thread-123")
    try:
        with caplog.at_level(logging.DEBUG, logger="fogg.tool_io"):
            assert await sample_tool("coffee") == {"query": "coffee", "items": [0, 1]}
    finally:
        request_account_id.reset(token)

    record = next(item for item in caplog.records if item.event == "agent.tool_io")
    assert record.fields["tool"] == "sample_tool"
    assert record.fields["caller"]["request_account_id"] == "thread-123"
    assert record.fields["outcome"] == "success"
    assert record.fields["error_type"] is None
    assert "inputs" not in record.fields
    assert "output" not in record.fields
    assert record.fields["duration_ms"] >= 0


def test_capture_tool_io_records_exceptions_and_preserves_them(caplog):
    @capture_tool_io
    def failing_tool(value: int) -> None:
        raise ValueError("bad input")

    with (
        caplog.at_level(logging.DEBUG, logger="fogg.tool_io"),
        pytest.raises(ValueError, match="bad input"),
    ):
        failing_tool(7)

    record = next(item for item in caplog.records if item.event == "agent.tool_io")
    assert record.fields["caller"]["request_account_id"] is None
    assert record.fields["outcome"] == "error"
    assert record.fields["error_type"] == "ValueError"
    assert "inputs" not in record.fields
    assert "output" not in record.fields
