"""PostgreSQL integration tests for the repository, migrations and lifespan."""

import asyncio
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.domain.entities import PriceTick
from app.domain.tickers import Ticker
from app.infrastructure.db.repository import SqlAlchemyPriceRepository
from app.main import create_app
from tests.integration.support import DATABASE_URL, run_migrations

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="TEST_DATABASE_URL is not set; integration tests need a disposable PostgreSQL database",
)


async def test_add_many_is_idempotent(session: AsyncSession) -> None:
    repository = SqlAlchemyPriceRepository(session)
    ticks = (
        PriceTick(ticker=Ticker.BTC_USD, price=Decimal("54358.74"), timestamp=1_000),
        PriceTick(ticker=Ticker.ETH_USD, price=Decimal("1619.59"), timestamp=1_000),
    )

    assert await repository.add_many(ticks) == 2
    await session.commit()
    assert await repository.add_many(ticks) == 0
    await session.commit()

    page = await repository.get_page(Ticker.BTC_USD, limit=10, offset=0)
    assert page.total == 1
    assert page.items[0].price == Decimal("54358.74")


async def test_latest_pagination_and_inclusive_period(session: AsyncSession) -> None:
    repository = SqlAlchemyPriceRepository(session)
    ticks = (
        PriceTick(ticker=Ticker.BTC_USD, price=Decimal("100"), timestamp=1_000),
        PriceTick(ticker=Ticker.BTC_USD, price=Decimal("200"), timestamp=2_000),
        PriceTick(ticker=Ticker.BTC_USD, price=Decimal("300"), timestamp=3_000),
        PriceTick(ticker=Ticker.ETH_USD, price=Decimal("10"), timestamp=2_500),
    )
    assert await repository.add_many(ticks) == 4
    await session.commit()

    latest = await repository.get_latest(Ticker.BTC_USD)
    assert latest is not None
    assert latest.timestamp == 3_000

    first_page = await repository.get_page(Ticker.BTC_USD, limit=2, offset=0)
    second_page = await repository.get_page(Ticker.BTC_USD, limit=2, offset=2)
    assert [tick.timestamp for tick in first_page.items] == [3_000, 2_000]
    assert second_page.total == 3
    assert [tick.timestamp for tick in second_page.items] == [1_000]

    period = await repository.get_page_in_period(
        Ticker.BTC_USD,
        from_ts=2_000,
        to_ts=3_000,
        limit=10,
        offset=0,
    )
    assert [tick.timestamp for tick in period.items] == [3_000, 2_000]


async def test_missing_data_returns_none_and_empty_page(session: AsyncSession) -> None:
    repository = SqlAlchemyPriceRepository(session)

    assert await repository.get_latest(Ticker.ETH_USD) is None
    page = await repository.get_page(Ticker.ETH_USD, limit=10, offset=0)
    assert page.items == ()
    assert page.total == 0


async def test_lifespan_opens_database_and_health_endpoint(tmp_path: Path) -> None:
    assert DATABASE_URL is not None
    settings = Settings(
        _env_file=None,
        database_url=DATABASE_URL,
        celery_data_dir=tmp_path,
        log_level="WARNING",
        environment="test",
    )
    application = create_app(settings)

    async with application.router.lifespan_context(application):
        transport = httpx.ASGITransport(app=application)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            health = await client.get("/health")
            root = await client.get("/")

    assert health.status_code == 200
    assert health.json() == {"status": "ok"}
    assert root.status_code == 200


async def _execute(sql: str) -> None:
    assert DATABASE_URL is not None
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    try:
        async with engine.begin() as connection:
            await connection.execute(text(sql))
    finally:
        await engine.dispose()


async def _fetch_legacy_rows() -> list[tuple[object, ...]]:
    assert DATABASE_URL is not None
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    try:
        async with engine.connect() as connection:
            result = await connection.execute(
                text("SELECT id, ticker, timestamp FROM price_ticks ORDER BY id")
            )
            return [tuple(row) for row in result]
    finally:
        await engine.dispose()


async def _assert_negative_timestamp_rejected() -> None:
    assert DATABASE_URL is not None
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    try:
        with pytest.raises(IntegrityError):
            async with engine.begin() as connection:
                await connection.execute(
                    text(
                        "INSERT INTO price_ticks (ticker, price, timestamp) "
                        "VALUES ('btc_usd', 1, -1)"
                    )
                )
    finally:
        await engine.dispose()


def test_migration_cleans_legacy_duplicates_and_negative_rows() -> None:
    run_migrations("downgrade", "0001")
    try:
        asyncio.run(_execute("TRUNCATE TABLE price_ticks RESTART IDENTITY"))
        asyncio.run(
            _execute(
                "INSERT INTO price_ticks (ticker, price, timestamp) VALUES "
                "('btc_usd', 100, 1000), "
                "('btc_usd', 100, 1000), "
                "('btc_usd', 100, -5)"
            )
        )

        run_migrations("upgrade", "head")
        rows = asyncio.run(_fetch_legacy_rows())

        assert len(rows) == 1
        assert rows[0][1] == "btc_usd"
        assert rows[0][2] == 1000
        asyncio.run(_assert_negative_timestamp_rejected())
    finally:
        run_migrations("upgrade", "head")
