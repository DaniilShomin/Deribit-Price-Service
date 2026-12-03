"""Structured logging tests."""

import json
import logging
import sys

from app.api.middleware import _safe_path
from app.core.logging import (
    ConsoleFormatter,
    ContextFilter,
    JsonFormatter,
    bind_request_id,
    bind_task_id,
    configure_logging,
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


def test_configure_logging_replaces_only_its_own_handler() -> None:
    root = logging.getLogger()
    original_handlers = list(root.handlers)
    original_level = root.level
    external = logging.NullHandler()
    root.addHandler(external)

    try:
        configure_logging("DEBUG", "json")
        app_handlers = [
            handler
            for handler in root.handlers
            if getattr(handler, "_deribit_price_service_handler", False)
        ]
        assert len(app_handlers) == 1
        assert isinstance(app_handlers[0].formatter, JsonFormatter)
        assert root.level == logging.DEBUG

        configure_logging("WARNING", "console")
        app_handlers = [
            handler
            for handler in root.handlers
            if getattr(handler, "_deribit_price_service_handler", False)
        ]
        assert len(app_handlers) == 1
        assert isinstance(app_handlers[0].formatter, ConsoleFormatter)
        assert external in root.handlers
        assert root.level == logging.WARNING
    finally:
        root.handlers[:] = original_handlers
        root.setLevel(original_level)


def test_safe_path_removes_control_characters_and_caps_length() -> None:
    assert _safe_path("/a\nb\tc") == "/a?b?c"
    assert _safe_path("/a\u0085b") == "/a?b"
    assert _safe_path("/a\u2028b") == "/a?b"
    assert _safe_path("/a\u2029b") == "/a?b"
    assert len(_safe_path("/" + "x" * 500)) == 200
