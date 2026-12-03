"""Domain entity invariants."""

from decimal import Decimal

import pytest

from app.domain.entities import PriceTick
from app.domain.tickers import Ticker


def test_price_tick_accepts_valid_values() -> None:
    tick = PriceTick(ticker=Ticker.BTC_USD, price=Decimal("54358.74"), timestamp=1_700_000_000)

    assert tick.ticker is Ticker.BTC_USD
    assert tick.price == Decimal("54358.74")


@pytest.mark.parametrize("price", [Decimal("0"), Decimal("-1")])
def test_price_tick_rejects_non_positive_price(price: Decimal) -> None:
    with pytest.raises(ValueError, match="positive"):
        PriceTick(ticker=Ticker.BTC_USD, price=price, timestamp=1_700_000_000)


def test_price_tick_requires_decimal_price() -> None:
    with pytest.raises(TypeError, match="Decimal"):
        PriceTick(ticker=Ticker.BTC_USD, price=1.5, timestamp=1_700_000_000)  # type: ignore[arg-type]


def test_price_tick_rejects_negative_timestamp() -> None:
    with pytest.raises(ValueError, match="negative"):
        PriceTick(ticker=Ticker.BTC_USD, price=Decimal("1"), timestamp=-1)
