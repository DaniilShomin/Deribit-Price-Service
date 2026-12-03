"""Token-bucket rate limiter tests."""

import pytest

from app.api.rate_limit import TokenBucketRateLimiter


def test_allows_a_burst_then_limits() -> None:
    now = [0.0]
    limiter = TokenBucketRateLimiter(
        requests_per_window=2,
        window_seconds=60,
        clock=lambda: now[0],
    )

    first = limiter.check("client")
    second = limiter.check("client")
    third = limiter.check("client")

    assert first.allowed is True
    assert first.remaining == 1
    assert second.allowed is True
    assert second.remaining == 0
    assert third.allowed is False
    assert third.remaining == 0
    assert third.retry_after_seconds == 30
    assert third.reset_after_seconds == 60


def test_refills_after_the_window() -> None:
    now = [0.0]
    limiter = TokenBucketRateLimiter(
        requests_per_window=2,
        window_seconds=60,
        clock=lambda: now[0],
    )
    limiter.check("client")
    limiter.check("client")
    assert limiter.check("client").allowed is False

    now[0] += 30
    decision = limiter.check("client")

    assert decision.allowed is True
    assert decision.remaining == 0


def test_keys_have_independent_buckets() -> None:
    limiter = TokenBucketRateLimiter(
        requests_per_window=1,
        window_seconds=60,
    )

    assert limiter.check("first").allowed is True
    assert limiter.check("first").allowed is False
    assert limiter.check("second").allowed is True


def test_full_table_rejects_new_key_without_resetting_active_buckets() -> None:
    now = [0.0]
    limiter = TokenBucketRateLimiter(
        requests_per_window=2,
        window_seconds=60,
        max_keys=2,
        clock=lambda: now[0],
    )
    assert limiter.check("a").allowed is True
    assert limiter.check("a").allowed is True
    assert limiter.check("b").allowed is True
    assert limiter.check("b").allowed is True

    denied = limiter.check("c")

    assert denied.allowed is False
    assert denied.retry_after_seconds == 60
    assert limiter.check("a").allowed is False


def test_expired_buckets_are_reclaimed_for_new_keys() -> None:
    now = [0.0]
    limiter = TokenBucketRateLimiter(
        requests_per_window=1,
        window_seconds=60,
        max_keys=1,
        clock=lambda: now[0],
    )
    assert limiter.check("old").allowed is True
    assert limiter.check("new").allowed is False

    now[0] += 60
    decision = limiter.check("new")

    assert decision.allowed is True

    now[0] += 60
    assert limiter.check("old").allowed is True


@pytest.mark.parametrize(
    ("requests_per_window", "window_seconds", "max_keys"),
    [(0, 60, 10), (1, 0, 10), (1, 60, 0)],
)
def test_rejects_invalid_configuration(
    requests_per_window: int,
    window_seconds: float,
    max_keys: int,
) -> None:
    with pytest.raises(ValueError):
        TokenBucketRateLimiter(
            requests_per_window=requests_per_window,
            window_seconds=window_seconds,
            max_keys=max_keys,
        )
