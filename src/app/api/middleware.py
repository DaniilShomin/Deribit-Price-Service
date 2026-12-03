"""HTTP request context and access logging."""

import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from app.core.logging import bind_request_id

logger = logging.getLogger(__name__)

REQUEST_ID_HEADER = "X-Request-ID"
# Client-supplied identifiers are echoed only when they are safe to log.
_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_MAX_PATH_LENGTH = 200


def _resolve_request_id(value: str | None) -> str:
    if value is not None and _REQUEST_ID_PATTERN.fullmatch(value):
        return value
    return uuid.uuid4().hex


def _safe_path(path: str) -> str:
    """Strip control characters before writing a user-controlled path to logs."""
    return _CONTROL_CHARS.sub("?", path)[:_MAX_PATH_LENGTH]


def add_request_logging(application: FastAPI) -> None:
    """Register middleware that logs every HTTP request with its duration."""

    @application.middleware("http")
    async def log_request(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = _resolve_request_id(request.headers.get(REQUEST_ID_HEADER))
        path = _safe_path(request.url.path)
        started = time.perf_counter()
        with bind_request_id(request_id):
            logger.debug(
                "HTTP request started",
                extra={"method": request.method, "path": path},
            )
            try:
                response = await call_next(request)
            except Exception:
                # Do not let an unhandled error escape without the correlation
                # header: clients and logs must agree on the request id.
                logger.exception(
                    "HTTP request failed",
                    extra={
                        "method": request.method,
                        "path": path,
                        "status": 500,
                        "duration_ms": round(
                            (time.perf_counter() - started) * 1000,
                            2,
                        ),
                    },
                )
                return JSONResponse(
                    status_code=500,
                    content={"detail": "Internal server error"},
                    headers={REQUEST_ID_HEADER: request_id},
                )

            logger.info(
                "HTTP request completed",
                extra={
                    "method": request.method,
                    "path": path,
                    "status": response.status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                },
            )
            response.headers[REQUEST_ID_HEADER] = request_id
            return response
