"""HTTP request context, rate limiting and access logging."""

import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from app.api.rate_limit import RateLimitDecision, TokenBucketRateLimiter
from app.core.config import Settings
from app.core.logging import bind_request_id

logger = logging.getLogger(__name__)

REQUEST_ID_HEADER = "X-Request-ID"
_RATE_LIMIT_EXEMPT_PATHS = frozenset(
    {
        "/docs",
        "/docs/oauth2-redirect",
        "/redoc",
        "/openapi.json",
    }
)
# Client-supplied identifiers are echoed only when they are safe to log.
_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
_MAX_PATH_LENGTH = 200
_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}


def _resolve_request_id(value: str | None) -> str:
    if value is not None and _REQUEST_ID_PATTERN.fullmatch(value):
        return value
    return uuid.uuid4().hex


def _safe_path(path: str) -> str:
    """Strip non-printable Unicode before writing a user-controlled path to logs."""
    sanitized = "".join(char if char.isprintable() else "?" for char in path)
    return sanitized[:_MAX_PATH_LENGTH]


def _is_rate_limit_exempt(path: str) -> bool:
    normalized = path.rstrip("/") or "/"
    return normalized in _RATE_LIMIT_EXEMPT_PATHS


def _rate_limit_headers(decision: RateLimitDecision) -> dict[str, str]:
    return {
        "X-RateLimit-Limit": str(decision.limit),
        "X-RateLimit-Remaining": str(decision.remaining),
        "X-RateLimit-Reset": str(decision.reset_after_seconds),
    }


def add_request_logging(application: FastAPI, settings: Settings) -> None:
    """Register middleware that rate limits and logs every HTTP request."""
    limiter = (
        TokenBucketRateLimiter(
            requests_per_window=settings.api_rate_limit_requests,
            window_seconds=settings.api_rate_limit_window_seconds,
            max_keys=settings.api_rate_limit_max_keys,
        )
        if settings.api_rate_limit_enabled
        else None
    )

    @application.middleware("http")
    async def log_request(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = _resolve_request_id(request.headers.get(REQUEST_ID_HEADER))
        path = _safe_path(request.url.path)
        started = time.perf_counter()
        client_key = request.client.host if request.client is not None else "unknown"

        with bind_request_id(request_id):
            logger.debug(
                "HTTP request started",
                extra={"method": request.method, "path": path},
            )

            decision: RateLimitDecision | None = None
            if limiter is not None and not _is_rate_limit_exempt(path):
                decision = limiter.check(client_key)
                if not decision.allowed:
                    duration_ms = round((time.perf_counter() - started) * 1000, 2)
                    logger.warning(
                        "HTTP request rate limited",
                        extra={
                            "method": request.method,
                            "path": path,
                            "status": 429,
                            "retry_after": decision.retry_after_seconds,
                            "duration_ms": duration_ms,
                        },
                    )
                    headers = {
                        REQUEST_ID_HEADER: request_id,
                        **_SECURITY_HEADERS,
                        **_rate_limit_headers(decision),
                        "Retry-After": str(decision.retry_after_seconds),
                    }
                    return JSONResponse(
                        status_code=429,
                        content={"detail": "Too many requests"},
                        headers=headers,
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
                headers = {REQUEST_ID_HEADER: request_id, **_SECURITY_HEADERS}
                if decision is not None:
                    headers.update(_rate_limit_headers(decision))
                return JSONResponse(
                    status_code=500,
                    content={"detail": "Internal server error"},
                    headers=headers,
                )

            if decision is not None:
                rate_headers = _rate_limit_headers(decision)
                for header, value in rate_headers.items():
                    response.headers[header] = value
            for header, value in _SECURITY_HEADERS.items():
                response.headers.setdefault(header, value)

            log_level = logging.DEBUG if path == "/health" else logging.INFO
            logger.log(
                log_level,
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
