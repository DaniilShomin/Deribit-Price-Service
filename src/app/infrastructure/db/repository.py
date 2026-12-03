"""SQLAlchemy implementation of the price repository port."""

import logging
import time
from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.dto import PricePage
from app.domain.entities import PriceTick
from app.domain.tickers import Ticker
from app.infrastructure.db.models import PriceTickModel

logger = logging.getLogger(__name__)


class SqlAlchemyPriceRepository:
    """Price repository backed by a SQLAlchemy async session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_many(self, ticks: Sequence[PriceTick]) -> int:
        if not ticks:
            return 0

        values = [
            {
                "ticker": tick.ticker,
                "price": tick.price,
                "timestamp": tick.timestamp,
            }
            for tick in ticks
        ]
        statement = (
            insert(PriceTickModel)
            .values(values)
            .on_conflict_do_nothing(index_elements=["ticker", "timestamp"])
            .returning(PriceTickModel.id)
        )
        started = time.perf_counter()
        result = await self._session.execute(statement)
        inserted = len(result.scalars().all())
        logger.debug(
            "Price batch inserted",
            extra={
                "inserted": inserted,
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            },
        )
        return inserted

    async def get_page(self, ticker: Ticker, *, limit: int, offset: int) -> PricePage:
        return await self._fetch_page(
            [PriceTickModel.ticker == ticker],
            limit=limit,
            offset=offset,
        )

    async def get_latest(self, ticker: Ticker) -> PriceTick | None:
        statement = (
            select(PriceTickModel)
            .where(PriceTickModel.ticker == ticker)
            .order_by(PriceTickModel.timestamp.desc(), PriceTickModel.id.desc())
            .limit(1)
        )
        model = await self._session.scalar(statement)
        return self._to_domain(model) if model is not None else None

    async def get_page_in_period(
        self,
        ticker: Ticker,
        *,
        from_ts: int | None,
        to_ts: int | None,
        limit: int,
        offset: int,
    ) -> PricePage:
        conditions: list[ColumnElement[bool]] = [PriceTickModel.ticker == ticker]
        if from_ts is not None:
            conditions.append(PriceTickModel.timestamp >= from_ts)
        if to_ts is not None:
            conditions.append(PriceTickModel.timestamp <= to_ts)
        return await self._fetch_page(conditions, limit=limit, offset=offset)

    async def _fetch_page(
        self,
        conditions: Sequence[ColumnElement[bool]],
        *,
        limit: int,
        offset: int,
    ) -> PricePage:
        if limit < 1:
            raise ValueError("limit must be positive")
        if offset < 0:
            raise ValueError("offset must not be negative")
        count_statement = select(func.count()).select_from(PriceTickModel).where(*conditions)
        total = int(await self._session.scalar(count_statement) or 0)

        statement = (
            select(PriceTickModel)
            .where(*conditions)
            .order_by(PriceTickModel.timestamp.desc(), PriceTickModel.id.desc())
            .limit(limit)
            .offset(offset)
        )
        models = (await self._session.scalars(statement)).all()
        return PricePage(
            items=tuple(self._to_domain(model) for model in models),
            total=total,
        )

    @staticmethod
    def _to_domain(model: PriceTickModel) -> PriceTick:
        return PriceTick(
            ticker=Ticker(model.ticker),
            price=Decimal(model.price),
            timestamp=model.timestamp,
        )
