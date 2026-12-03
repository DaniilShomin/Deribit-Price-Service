"""Shared test doubles."""

from collections.abc import Mapping, Sequence
from decimal import Decimal

from app.application.dto import PricePage
from app.domain.entities import PriceTick
from app.domain.tickers import Ticker


class FakeClock:
    def __init__(self, timestamp: int = 1_700_000_000) -> None:
        self.timestamp = timestamp
        self.calls = 0

    def unix_timestamp(self) -> int:
        self.calls += 1
        return self.timestamp


class StubIndexPriceProvider:
    def __init__(self, results: Mapping[Ticker, Decimal | Exception]) -> None:
        self._results = dict(results)
        self.calls: list[Ticker] = []

    async def get_index_price(self, ticker: Ticker) -> Decimal:
        self.calls.append(ticker)
        result = self._results[ticker]
        if isinstance(result, Exception):
            raise result
        return result


class InMemoryPriceRepository:
    """Simple repository double that keeps ticks in insertion order."""

    def __init__(self, ticks: Sequence[PriceTick] = ()) -> None:
        self.ticks = list(ticks)
        self.added: list[PriceTick] = []
        self.last_page_args: dict[str, int | Ticker] | None = None
        self.last_period_args: dict[str, int | Ticker | None] | None = None

    async def add_many(self, ticks: Sequence[PriceTick]) -> int:
        self.added.extend(ticks)
        self.ticks.extend(ticks)
        return len(ticks)

    async def get_page(self, ticker: Ticker, *, limit: int, offset: int) -> PricePage:
        self.last_page_args = {"ticker": ticker, "limit": limit, "offset": offset}
        matches = self._newest_first(ticker)
        return PricePage(
            items=tuple(matches[offset : offset + limit]),
            total=len(matches),
        )

    async def get_latest(self, ticker: Ticker) -> PriceTick | None:
        matches = self._newest_first(ticker)
        return matches[0] if matches else None

    async def get_page_in_period(
        self,
        ticker: Ticker,
        *,
        from_ts: int | None,
        to_ts: int | None,
        limit: int,
        offset: int,
    ) -> PricePage:
        self.last_period_args = {
            "ticker": ticker,
            "from_ts": from_ts,
            "to_ts": to_ts,
            "limit": limit,
            "offset": offset,
        }
        matches = [
            tick
            for tick in self._newest_first(ticker)
            if (from_ts is None or tick.timestamp >= from_ts)
            and (to_ts is None or tick.timestamp <= to_ts)
        ]
        return PricePage(
            items=tuple(matches[offset : offset + limit]),
            total=len(matches),
        )

    def _newest_first(self, ticker: Ticker) -> list[PriceTick]:
        indexed = [
            (position, tick) for position, tick in enumerate(self.ticks) if tick.ticker == ticker
        ]
        indexed.sort(key=lambda pair: (pair[1].timestamp, pair[0]), reverse=True)
        return [tick for _, tick in indexed]
