"""Application services containing business logic."""

import asyncio
import logging
from collections.abc import Sequence

from app.application.dto import CollectionResult, PricePage
from app.application.errors import InvalidPeriodError, PriceCollectionError
from app.application.ports import Clock, IndexPriceProvider, PriceRepository
from app.domain.entities import PriceTick
from app.domain.tickers import Ticker

logger = logging.getLogger(__name__)


class PriceCollectionService:
    """Fetches index prices and stores them as a single batch."""

    def __init__(
        self,
        *,
        repository: PriceRepository,
        provider: IndexPriceProvider,
        clock: Clock,
        tickers: Sequence[Ticker],
    ) -> None:
        if not tickers:
            raise ValueError("at least one ticker must be configured")
        if len(set(tickers)) != len(tickers):
            raise ValueError("tickers must be unique")
        self._repository = repository
        self._provider = provider
        self._clock = clock
        self._tickers = tuple(tickers)

    async def collect(self) -> CollectionResult:
        """Fetch all configured prices concurrently and persist successful ones.

        A failure for one ticker does not discard prices fetched for the other
        tickers. If every request fails, an error is raised so Celery can retry
        the whole task.
        """
        results = await asyncio.gather(
            *(self._provider.get_index_price(ticker) for ticker in self._tickers),
            return_exceptions=True,
        )
        timestamp = self._clock.unix_timestamp()

        ticks: list[PriceTick] = []
        failed_tickers: list[Ticker] = []
        for ticker, result in zip(self._tickers, results, strict=True):
            if isinstance(result, BaseException):
                if isinstance(result, asyncio.CancelledError) or not isinstance(result, Exception):
                    # Never turn process-level signals (KeyboardInterrupt,
                    # SystemExit) into an ordinary provider failure.
                    raise result
                failed_tickers.append(ticker)
                logger.warning(
                    "Failed to fetch index price for %s: %s",
                    ticker.value,
                    result,
                    exc_info=result,
                    extra={"ticker": ticker.value},
                )
                continue
            ticks.append(PriceTick(ticker=ticker, price=result, timestamp=timestamp))

        if ticks:
            await self._repository.add_many(ticks)

        if not ticks:
            failed = ", ".join(ticker.value for ticker in failed_tickers)
            raise PriceCollectionError(f"Could not fetch any index price: {failed}")

        return CollectionResult(saved=len(ticks), failed_tickers=tuple(failed_tickers))


class PriceQueryService:
    """Read operations over stored price ticks."""

    def __init__(self, repository: PriceRepository) -> None:
        self._repository = repository

    async def list_prices(self, ticker: Ticker, *, limit: int, offset: int) -> PricePage:
        return await self._repository.get_page(ticker, limit=limit, offset=offset)

    async def get_latest_price(self, ticker: Ticker) -> PriceTick | None:
        return await self._repository.get_latest(ticker)

    async def list_prices_in_period(
        self,
        ticker: Ticker,
        *,
        from_ts: int | None,
        to_ts: int | None,
        limit: int,
        offset: int,
    ) -> PricePage:
        if from_ts is None and to_ts is None:
            raise InvalidPeriodError("At least one of 'from' or 'to' must be provided")
        if from_ts is not None and to_ts is not None and from_ts > to_ts:
            raise InvalidPeriodError("'from' must be less than or equal to 'to'")
        return await self._repository.get_page_in_period(
            ticker,
            from_ts=from_ts,
            to_ts=to_ts,
            limit=limit,
            offset=offset,
        )
