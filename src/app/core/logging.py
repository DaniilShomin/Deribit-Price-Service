"""Logging setup shared by the API and background jobs."""

import json
import logging
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from datetime import UTC, datetime
from typing import Any, Literal

_REQUEST_ID: ContextVar[str | None] = ContextVar("request_id", default=None)
_TASK_ID: ContextVar[str | None] = ContextVar("task_id", default=None)

_APP_HANDLER_ATTR = "_deribit_price_service_handler"

# Stable fields emitted by application log calls. Keeping an allowlist avoids
# leaking arbitrary objects from third-party libraries into structured logs.
_EXTRA_FIELDS = (
    "request_id",
    "task_id",
    "method",
    "path",
    "status",
    "duration_ms",
    "retry_after",
    "ticker",
    "tickers",
    "attempt",
    "saved",
    "inserted",
    "failed",
    "error",
    "error_type",
    "timestamp",
)


class ContextFilter(logging.Filter):
    """Inject the current request/task identifiers into every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "request_id"):
            record.request_id = _REQUEST_ID.get()
        if not hasattr(record, "task_id"):
            record.task_id = _TASK_ID.get()
        return True


def _extras(record: logging.LogRecord) -> dict[str, Any]:
    return {
        name: value for name in _EXTRA_FIELDS if (value := getattr(record, name, None)) is not None
    }


class JsonFormatter(logging.Formatter):
    """Render one JSON object per line for machine-readable logs."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        payload.update(_extras(record))
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


class ConsoleFormatter(logging.Formatter):
    """Render readable logs for local development."""

    def __init__(self) -> None:
        super().__init__(
            "%(asctime)s %(levelname)s [%(name)s] %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S%z",
        )

    def format(self, record: logging.LogRecord) -> str:
        message = super().format(record)
        extras = _extras(record)
        if not extras:
            return message
        context = " ".join(f"{key}={value}" for key, value in extras.items())
        return f"{message} ({context})"


def configure_logging(
    level: str,
    log_format: Literal["console", "json"] = "console",
) -> None:
    """Configure one stdout handler for the whole process.

    Only the handler installed by this function is replaced; handlers owned by
    the host application (pytest, uvicorn, an APM agent) are preserved.
    """
    formatter: logging.Formatter = JsonFormatter() if log_format == "json" else ConsoleFormatter()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)
    handler.addFilter(ContextFilter())
    setattr(handler, _APP_HANDLER_ATTR, True)

    root = logging.getLogger()
    for existing in list(root.handlers):
        if getattr(existing, _APP_HANDLER_ATTR, False):
            root.removeHandler(existing)
            existing.close()
    root.addHandler(handler)
    root.setLevel(level)


@contextmanager
def bind_request_id(request_id: str) -> Iterator[None]:
    """Attach an HTTP request identifier to logs emitted inside the block."""
    token: Token[str | None] = _REQUEST_ID.set(request_id)
    try:
        yield
    finally:
        _REQUEST_ID.reset(token)


@contextmanager
def bind_task_id(task_id: str) -> Iterator[None]:
    """Attach a Celery task identifier to logs emitted inside the block."""
    token: Token[str | None] = _TASK_ID.set(task_id)
    try:
        yield
    finally:
        _TASK_ID.reset(token)
