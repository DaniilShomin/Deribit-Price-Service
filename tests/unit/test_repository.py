"""Unit-level guards for the SQL repository port."""

from typing import cast

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.tickers import Ticker
from app.infrastructure.db.repository import SqlAlchemyPriceRepository


def _repository() -> SqlAlchemyPriceRepository:
    # Validation happens before the session is touched.
    return SqlAlchemyPriceRepository(cast(AsyncSession, object()))


@pytest.mark.parametrize("limit", [0, -1])
async def test_get_page_rejects_non_positive_limit(limit: int) -> None:
    with pytest.raises(ValueError, match="limit"):
        await _repository().get_page(Ticker.BTC_USD, limit=limit, offset=0)


async def test_get_page_rejects_negative_offset() -> None:
    with pytest.raises(ValueError, match="offset"):
        await _repository().get_page(Ticker.BTC_USD, limit=10, offset=-1)


@pytest.mark.parametrize("limit", [0, -1])
async def test_get_page_in_period_rejects_non_positive_limit(limit: int) -> None:
    with pytest.raises(ValueError, match="limit"):
        await _repository().get_page_in_period(
            Ticker.BTC_USD,
            from_ts=1,
            to_ts=2,
            limit=limit,
            offset=0,
        )
