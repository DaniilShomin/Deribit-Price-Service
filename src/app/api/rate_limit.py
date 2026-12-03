"""In-process token-bucket rate limiting for the public API."""

import math
import time
from collections import OrderedDict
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

    The key table is an LRU ordered by last use. When it is full, expired
    buckets are reclaimed first; if every bucket is still active, new keys are
    rejected instead of evicting an active client and resetting its quota.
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
        self._buckets: OrderedDict[str, _Bucket] = OrderedDict()

    def check(self, key: str) -> RateLimitDecision:
        """Consume one token for ``key`` and return the decision."""
        now = self._clock()
        bucket = self._buckets.get(key)
        if bucket is None:
            self._evict_expired(now)
            if len(self._buckets) >= self._max_keys:
                return self._table_full_decision(now)
            bucket = _Bucket(tokens=self._capacity, updated_at=now)
            self._buckets[key] = bucket
        else:
            elapsed = max(0.0, now - bucket.updated_at)
            bucket.tokens = min(
                self._capacity,
                bucket.tokens + elapsed * self._refill_per_second,
            )
            bucket.updated_at = now
            self._buckets.move_to_end(key)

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

    def _evict_expired(self, now: float) -> None:
        """Drop idle buckets from the front of the LRU in O(1) per bucket."""
        while self._buckets:
            key, bucket = next(iter(self._buckets.items()))
            if now - bucket.updated_at < self._window_seconds:
                break
            del self._buckets[key]

    def _table_full_decision(self, now: float) -> RateLimitDecision:
        """Reject a new key without evicting an active client's bucket."""
        retry_after = 1
        if self._buckets:
            _, oldest = next(iter(self._buckets.items()))
            retry_after = max(
                1,
                math.ceil(oldest.updated_at + self._window_seconds - now),
            )
        return RateLimitDecision(
            allowed=False,
            limit=int(self._capacity),
            remaining=0,
            reset_after_seconds=retry_after,
            retry_after_seconds=retry_after,
        )
