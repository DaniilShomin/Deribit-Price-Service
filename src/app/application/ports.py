"""Ports (interfaces) implemented by infrastructure adapters."""

from collections.abc import Sequence
from decimal import Decimal
from typing import Protocol

from app.application.dto import PricePage
from app.domain.entities import PriceTick
from app.domain.tickers import Ticker


class Clock(Protocol):
    """Provides the current wall-clock time as a UNIX timestamp."""

    def unix_timestamp(self) -> int: ...


class IndexPriceProvider(Protocol):
    """Fetches the current index price for a ticker."""

    async def get_index_price(self, ticker: Ticker) -> Decimal: ...


class PriceRepository(Protocol):
    """Persistence contract for price ticks."""

    async def add_many(self, ticks: Sequence[PriceTick]) -> int:
        """Insert ticks and return the number of rows actually inserted.

        Duplicates are ignored by the database. The caller commits the
        transaction.
        """

    async def get_page(self, ticker: Ticker, *, limit: int, offset: int) -> PricePage:
        """Return ticks for a ticker, newest first."""

    async def get_latest(self, ticker: Ticker) -> PriceTick | None:
        """Return the newest tick for a ticker, if any."""

    async def get_page_in_period(
        self,
        ticker: Ticker,
        *,
        from_ts: int | None,
        to_ts: int | None,
        limit: int,
        offset: int,
    ) -> PricePage:
        """Return ticks inside an inclusive UNIX timestamp range, newest first."""
