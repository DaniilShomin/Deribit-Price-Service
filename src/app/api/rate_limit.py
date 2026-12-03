"""In-process token-bucket rate limiting for the public API."""

import math
import time
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    """Outcome of one rate-limit check."""

    allowed: bool
    limit: int
    remaining: int
    reset_after_seconds: int
    retry_after_seconds: int


@dataclass(slots=True)
class _Bucket:
    tokens: float
    updated_at: float


class TokenBucketRateLimiter:
    """Per-key token bucket.

    The limiter lives in one process, so its state is not shared between
    uvicorn workers or application replicas. For a single-process deployment
    this is enough and avoids a Redis dependency.
    """

    def __init__(
        self,
        *,
        requests_per_window: int,
        window_seconds: float,
        max_keys: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if requests_per_window < 1:
            raise ValueError("requests_per_window must be at least 1")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be positive")
        if max_keys < 1:
            raise ValueError("max_keys must be at least 1")

        self._capacity = float(requests_per_window)
        self._refill_per_second = requests_per_window / window_seconds
        self._window_seconds = window_seconds
        self._max_keys = max_keys
        self._clock = clock
        self._buckets: dict[str, _Bucket] = {}

    def check(self, key: str) -> RateLimitDecision:
        """Consume one token for ``key`` and return the decision."""
        now = self._clock()
        bucket = self._buckets.get(key)
        if bucket is None:
            self._make_room(now)
            bucket = _Bucket(tokens=self._capacity, updated_at=now)
            self._buckets[key] = bucket
        else:
            elapsed = max(0.0, now - bucket.updated_at)
            bucket.tokens = min(
                self._capacity,
                bucket.tokens + elapsed * self._refill_per_second,
            )
            bucket.updated_at = now

        allowed = bucket.tokens >= 1.0
        if allowed:
            bucket.tokens -= 1.0

        retry_after = 0
        if not allowed:
            missing = 1.0 - bucket.tokens
            retry_after = max(1, math.ceil(missing / self._refill_per_second))

        return RateLimitDecision(
            allowed=allowed,
            limit=int(self._capacity),
            remaining=max(0, math.floor(bucket.tokens)),
            reset_after_seconds=max(
                0,
                math.ceil((self._capacity - bucket.tokens) / self._refill_per_second),
            ),
            retry_after_seconds=retry_after,
        )

    def _make_room(self, now: float) -> None:
        """Drop idle buckets when the key table reaches its limit."""
        if len(self._buckets) < self._max_keys:
            return

        stale = [
            key
            for key, bucket in self._buckets.items()
            if now - bucket.updated_at >= self._window_seconds
        ]
        for key in stale:
            del self._buckets[key]

        if len(self._buckets) >= self._max_keys:
            oldest = min(
                self._buckets,
                key=lambda candidate: self._buckets[candidate].updated_at,
            )
            del self._buckets[oldest]
