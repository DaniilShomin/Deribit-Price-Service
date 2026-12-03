"""aiohttp client for the Deribit public market data API."""

import asyncio
import logging
import math
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from typing import Any

import aiohttp

from app.domain.tickers import Ticker

logger = logging.getLogger(__name__)


class DeribitClientError(Exception):
    """Raised when an index price cannot be obtained from Deribit."""

    def __init__(
        self,
        message: str,
        *,
        retry_after: float | None = None,
        retryable: bool = True,
    ) -> None:
        super().__init__(message)
        self.retry_after = retry_after
        self.retryable = retryable


class DeribitRateLimitError(DeribitClientError):
    """Raised when Deribit asks the client to slow down."""


def _parse_retry_after(value: str | None) -> float | None:
    """Parse a ``Retry-After`` header in seconds or HTTP-date form."""
    if value is None or not value.strip():
        return None

    raw = value.strip()
    try:
        seconds = float(raw)
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(raw)
        except (TypeError, ValueError, OverflowError):
            return None
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=UTC)
        seconds = (retry_at - datetime.now(UTC)).total_seconds()

    if not math.isfinite(seconds):
        return None
    return max(0.0, seconds)


class DeribitIndexPriceClient:
    """Fetches index prices from Deribit over HTTP.

    The client owns no connection state: an ``aiohttp.ClientSession`` is
    injected by the composition root and is reused across requests. Transient
    failures are retried with exponential backoff.
    """

    def __init__(
        self,
        *,
        session: aiohttp.ClientSession,
        base_url: str,
        max_attempts: int = 3,
        retry_backoff_seconds: float = 0.5,
        max_retry_after_seconds: float = 30.0,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if retry_backoff_seconds < 0:
            raise ValueError("retry_backoff_seconds must not be negative")
        if max_retry_after_seconds <= 0:
            raise ValueError("max_retry_after_seconds must be positive")
        self._session = session
        self._base_url = base_url.rstrip("/")
        self._max_attempts = max_attempts
        self._retry_backoff_seconds = retry_backoff_seconds
        self._max_retry_after_seconds = max_retry_after_seconds

    async def get_index_price(self, ticker: Ticker) -> Decimal:
        """Return the current index price for ``ticker``.

        Raises:
            DeribitClientError: if all attempts fail or the response is invalid.
        """
        last_error: DeribitClientError | None = None
        attempts_made = 0
        url = f"{self._base_url}/public/get_index_price"
        params = {"index_name": ticker.value}

        for attempt in range(1, self._max_attempts + 1):
            started = time.perf_counter()
            try:
                payload = await self._request_json(url, params)
                price = self._extract_index_price(payload, ticker)
                logger.debug(
                    "Deribit request succeeded",
                    extra={
                        "ticker": ticker.value,
                        "attempt": attempt,
                        "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                    },
                )
                return price
            except DeribitClientError as exc:
                last_error = exc
                attempts_made = attempt
                if attempt == self._max_attempts or not exc.retryable:
                    break
                delay = self._retry_backoff_seconds * (2 ** (attempt - 1))
                retry_after = getattr(exc, "retry_after", None)
                if retry_after is not None:
                    delay = max(delay, retry_after)
                delay = min(delay, self._max_retry_after_seconds)
                logger.warning(
                    "Deribit request failed for %s (attempt %d/%d): %s; retrying in %.2fs",
                    ticker.value,
                    attempt,
                    self._max_attempts,
                    exc,
                    delay,
                    extra={
                        "ticker": ticker.value,
                        "attempt": attempt,
                        "retry_after": retry_after,
                        "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                    },
                )
                if delay > 0:
                    await asyncio.sleep(delay)

        message = (
            f"Could not fetch {ticker.value} from Deribit after "
            f"{attempts_made or self._max_attempts} attempt(s)"
        )
        retry_after = getattr(last_error, "retry_after", None)
        retryable = getattr(last_error, "retryable", True)
        if isinstance(last_error, DeribitRateLimitError):
            raise DeribitRateLimitError(
                message,
                retry_after=retry_after,
                retryable=retryable,
            ) from last_error
        raise DeribitClientError(
            message,
            retry_after=retry_after,
            retryable=retryable,
        ) from last_error

    async def _request_json(self, url: str, params: Mapping[str, str]) -> Any:
        try:
            async with self._session.get(url, params=params) as response:
                if response.status in (408, 425, 429) or 500 <= response.status < 600:
                    body = (await response.text())[:200]
                    retry_after = _parse_retry_after(response.headers.get("Retry-After"))
                    error_type = (
                        DeribitRateLimitError if response.status == 429 else DeribitClientError
                    )
                    raise error_type(
                        f"Deribit returned HTTP {response.status} for {params['index_name']}: "
                        f"{body!r}",
                        retry_after=retry_after,
                        retryable=True,
                    )
                if response.status != 200:
                    body = (await response.text())[:200]
                    raise DeribitClientError(
                        f"Deribit returned HTTP {response.status}: {body!r}",
                        retryable=False,
                    )
                return await response.json(content_type=None)
        except DeribitClientError:
            raise
        except (TimeoutError, aiohttp.ClientError, ValueError) as exc:
            raise DeribitClientError(f"Deribit request failed: {exc}") from exc

    @staticmethod
    def _extract_index_price(payload: Any, ticker: Ticker) -> Decimal:
        if not isinstance(payload, Mapping):
            raise DeribitClientError(f"Unexpected Deribit response type: {type(payload).__name__}")

        if error := payload.get("error"):
            raise DeribitClientError(f"Deribit API error for {ticker.value}: {error!r}")

        result = payload.get("result")
        if not isinstance(result, Mapping):
            raise DeribitClientError(f"Deribit response has no 'result' for {ticker.value}")

        raw_price = result.get("index_price")
        if isinstance(raw_price, bool) or not isinstance(raw_price, (int, float, str)):
            raise DeribitClientError(
                f"Deribit response has no numeric 'index_price' for {ticker.value}"
            )

        try:
            price = Decimal(str(raw_price))
        except (InvalidOperation, ValueError) as exc:
            raise DeribitClientError(
                f"Deribit returned an invalid index price for {ticker.value}: {raw_price!r}"
            ) from exc

        if not price.is_finite() or price <= Decimal("0"):
            raise DeribitClientError(
                f"Deribit returned an invalid index price for {ticker.value}: {price}"
            )
        return price
