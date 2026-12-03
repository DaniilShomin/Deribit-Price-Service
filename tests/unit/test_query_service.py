"""Tests for price query business rules."""

from decimal import Decimal

import pytest

from app.application.errors import InvalidPeriodError
from app.application.services import PriceQueryService
from app.domain.entities import PriceTick
from app.domain.tickers import Ticker
from tests.support import InMemoryPriceRepository


def _repository() -> InMemoryPriceRepository:
    return InMemoryPriceRepository(
        [
            PriceTick(ticker=Ticker.BTC_USD, price=Decimal("100"), timestamp=1_000),
            PriceTick(ticker=Ticker.BTC_USD, price=Decimal("200"), timestamp=2_000),
            PriceTick(ticker=Ticker.BTC_USD, price=Decimal("300"), timestamp=3_000),
            PriceTick(ticker=Ticker.ETH_USD, price=Decimal("10"), timestamp=2_500),
        ]
    )


async def test_list_prices_returns_only_requested_ticker_newest_first() -> None:
    service = PriceQueryService(_repository())

    page = await service.list_prices(Ticker.BTC_USD, limit=10, offset=0)

    assert [tick.timestamp for tick in page.items] == [3_000, 2_000, 1_000]
    assert page.total == 3


async def test_list_prices_applies_pagination() -> None:
    service = PriceQueryService(_repository())

    page = await service.list_prices(Ticker.BTC_USD, limit=1, offset=1)

    assert [tick.timestamp for tick in page.items] == [2_000]
    assert page.total == 3


async def test_get_latest_price_returns_newest_tick() -> None:
    service = PriceQueryService(_repository())

    tick = await service.get_latest_price(Ticker.BTC_USD)

    assert tick is not None
    assert tick.timestamp == 3_000


async def test_get_latest_price_returns_none_for_unknown_ticker_data() -> None:
    service = PriceQueryService(InMemoryPriceRepository())

    assert await service.get_latest_price(Ticker.ETH_USD) is None


async def test_period_filter_passes_inclusive_bounds_to_repository() -> None:
    repository = _repository()
    service = PriceQueryService(repository)

    page = await service.list_prices_in_period(
        Ticker.BTC_USD,
        from_ts=2_000,
        to_ts=3_000,
        limit=10,
        offset=0,
    )

    assert [tick.timestamp for tick in page.items] == [3_000, 2_000]
    assert repository.last_period_args == {
        "ticker": Ticker.BTC_USD,
        "from_ts": 2_000,
        "to_ts": 3_000,
        "limit": 10,
        "offset": 0,
    }


async def test_period_filter_allows_only_lower_bound() -> None:
    service = PriceQueryService(_repository())

    page = await service.list_prices_in_period(
        Ticker.BTC_USD,
        from_ts=2_000,
        to_ts=None,
        limit=10,
        offset=0,
    )

    assert [tick.timestamp for tick in page.items] == [3_000, 2_000]


async def test_period_filter_requires_a_bound() -> None:
    service = PriceQueryService(_repository())

    with pytest.raises(InvalidPeriodError, match="At least one"):
        await service.list_prices_in_period(
            Ticker.BTC_USD,
            from_ts=None,
            to_ts=None,
            limit=10,
            offset=0,
        )


async def test_period_filter_rejects_inverted_bounds() -> None:
    service = PriceQueryService(_repository())

    with pytest.raises(InvalidPeriodError, match="less than or equal"):
        await service.list_prices_in_period(
            Ticker.BTC_USD,
            from_ts=3_000,
            to_ts=2_000,
            limit=10,
            offset=0,
        )
