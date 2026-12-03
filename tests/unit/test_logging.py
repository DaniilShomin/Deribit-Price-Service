"""Structured logging tests."""

import json
import logging
import sys

from app.core.logging import (
    ConsoleFormatter,
    ContextFilter,
    JsonFormatter,
    bind_request_id,
    bind_task_id,
)


def _record(message: str = "hello %s", args: tuple[object, ...] = ("world",)) -> logging.LogRecord:
    return logging.LogRecord(
        "test.logger",
        logging.INFO,
        __file__,
        10,
        message,
        args,
        None,
    )


def test_json_formatter_includes_context_and_extra_fields() -> None:
    record = _record()
    record.ticker = "btc_usd"
    record.duration_ms = 12.5

    with bind_request_id("req-1"), bind_task_id("task-1"):
        ContextFilter().filter(record)

    payload = json.loads(JsonFormatter().format(record))

    assert payload["level"] == "INFO"
    assert payload["logger"] == "test.logger"
    assert payload["message"] == "hello world"
    assert payload["request_id"] == "req-1"
    assert payload["task_id"] == "task-1"
    assert payload["ticker"] == "btc_usd"
    assert payload["duration_ms"] == 12.5
    assert "exception" not in payload


def test_context_is_cleared_after_the_block() -> None:
    with bind_request_id("req-1"), bind_task_id("task-1"):
        pass

    record = _record()
    ContextFilter().filter(record)

    assert record.request_id is None
    assert record.task_id is None


def test_json_formatter_serializes_exceptions() -> None:
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        record = _record("failed", ())
        record.exc_info = sys.exc_info()

    payload = json.loads(JsonFormatter().format(record))

    assert "RuntimeError: boom" in payload["exception"]


def test_console_formatter_appends_context() -> None:
    record = _record("done", ())
    record.request_id = "req-1"
    record.status = 200

    rendered = ConsoleFormatter().format(record)

    assert "done" in rendered
    assert "request_id=req-1" in rendered
    assert "status=200" in rendered
