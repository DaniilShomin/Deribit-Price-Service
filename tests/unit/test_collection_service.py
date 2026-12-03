"""Tests for the price collection service."""

from decimal import Decimal

import pytest

from app.application.dto import CollectionResult
from app.application.errors import PriceCollectionError
from app.application.services import PriceCollectionService
from app.domain.entities import PriceTick
from app.domain.tickers import Ticker
from app.infrastructure.deribit.client import DeribitClientError, DeribitRateLimitError
from tests.support import FakeClock, InMemoryPriceRepository, StubIndexPriceProvider


def _service(
    provider: StubIndexPriceProvider,
    repository: InMemoryPriceRepository,
    clock: FakeClock,
    *,
    tickers: tuple[Ticker, ...] = (Ticker.BTC_USD, Ticker.ETH_USD),
) -> PriceCollectionService:
    return PriceCollectionService(
        repository=repository,
        provider=provider,
        clock=clock,
        tickers=tickers,
    )


async def test_collect_saves_both_prices_with_one_timestamp() -> None:
    repository = InMemoryPriceRepository()
    clock = FakeClock(timestamp=1_700_000_123)
    provider = StubIndexPriceProvider(
        {
            Ticker.BTC_USD: Decimal("54358.74"),
            Ticker.ETH_USD: Decimal("1619.59"),
        }
    )

    result = await _service(provider, repository, clock).collect()

    assert result == CollectionResult(saved=2, failed_tickers=())
    assert repository.added == [
        PriceTick(ticker=Ticker.BTC_USD, price=Decimal("54358.74"), timestamp=1_700_000_123),
        PriceTick(ticker=Ticker.ETH_USD, price=Decimal("1619.59"), timestamp=1_700_000_123),
    ]
    assert clock.calls == 1
    assert provider.calls == [Ticker.BTC_USD, Ticker.ETH_USD]


async def test_collect_keeps_successful_price_when_other_request_fails() -> None:
    repository = InMemoryPriceRepository()
    provider = StubIndexPriceProvider(
        {
            Ticker.BTC_USD: Decimal("54358.74"),
            Ticker.ETH_USD: RuntimeError("deribit is down"),
        }
    )

    result = await _service(provider, repository, FakeClock()).collect()

    assert result == CollectionResult(saved=1, failed_tickers=(Ticker.ETH_USD,))
    assert [tick.ticker for tick in repository.added] == [Ticker.BTC_USD]


async def test_collect_propagates_retry_after_from_partial_failure() -> None:
    repository = InMemoryPriceRepository()
    provider = StubIndexPriceProvider(
        {
            Ticker.BTC_USD: Decimal("54358.74"),
            Ticker.ETH_USD: DeribitRateLimitError("limited", retry_after=30),
        }
    )

    result = await _service(provider, repository, FakeClock()).collect()

    assert result == CollectionResult(
        saved=1,
        failed_tickers=(Ticker.ETH_USD,),
        retry_after_seconds=30.0,
    )


async def test_collect_marks_partial_failure_non_retryable_when_provider_says_so() -> None:
    repository = InMemoryPriceRepository()
    provider = StubIndexPriceProvider(
        {
            Ticker.BTC_USD: Decimal("54358.74"),
            Ticker.ETH_USD: DeribitClientError("bad request", retryable=False),
        }
    )

    result = await _service(provider, repository, FakeClock()).collect()

    assert result.failed_tickers == (Ticker.ETH_USD,)
    assert result.retryable is False


async def test_collect_marks_total_failure_non_retryable_when_all_errors_are_permanent() -> None:
    repository = InMemoryPriceRepository()
    provider = StubIndexPriceProvider(
        {
            Ticker.BTC_USD: DeribitClientError("forbidden", retryable=False),
            Ticker.ETH_USD: DeribitClientError("not found", retryable=False),
        }
    )

    with pytest.raises(PriceCollectionError) as error:
        await _service(provider, repository, FakeClock()).collect()

    assert error.value.retryable is False
    assert repository.added == []


async def test_collect_retries_when_at_least_one_failure_is_transient() -> None:
    repository = InMemoryPriceRepository()
    provider = StubIndexPriceProvider(
        {
            Ticker.BTC_USD: DeribitClientError("forbidden", retryable=False),
            Ticker.ETH_USD: RuntimeError("temporary network failure"),
        }
    )

    with pytest.raises(PriceCollectionError) as error:
        await _service(provider, repository, FakeClock()).collect()

    assert error.value.retryable is True


async def test_collect_uses_largest_retry_after_when_every_request_fails() -> None:
    repository = InMemoryPriceRepository()
    provider = StubIndexPriceProvider(
        {
            Ticker.BTC_USD: DeribitRateLimitError("limited", retry_after=10),
            Ticker.ETH_USD: DeribitRateLimitError("limited", retry_after=30),
        }
    )

    with pytest.raises(PriceCollectionError) as error:
        await _service(provider, repository, FakeClock()).collect()

    assert error.value.retry_after_seconds == 30.0
    assert repository.added == []


async def test_collect_raises_when_every_request_fails() -> None:
    repository = InMemoryPriceRepository()
    provider = StubIndexPriceProvider(
        {
            Ticker.BTC_USD: RuntimeError("boom"),
            Ticker.ETH_USD: RuntimeError("boom"),
        }
    )

    with pytest.raises(PriceCollectionError, match="btc_usd, eth_usd"):
        await _service(provider, repository, FakeClock()).collect()

    assert repository.added == []


async def test_collect_requires_at_least_one_ticker() -> None:
    with pytest.raises(ValueError, match="at least one ticker"):
        _service(StubIndexPriceProvider({}), InMemoryPriceRepository(), FakeClock(), tickers=())


async def test_collect_requires_unique_tickers() -> None:
    with pytest.raises(ValueError, match="unique"):
        _service(
            StubIndexPriceProvider({}),
            InMemoryPriceRepository(),
            FakeClock(),
            tickers=(Ticker.BTC_USD, Ticker.BTC_USD),
        )
