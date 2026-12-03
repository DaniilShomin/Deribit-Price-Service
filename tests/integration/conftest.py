"""Fixtures for optional PostgreSQL integration tests."""

from collections.abc import AsyncIterator, Iterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from tests.integration.support import DATABASE_URL, run_migrations

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="TEST_DATABASE_URL is not set; integration tests need a disposable PostgreSQL database",
)


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> Iterator[None]:
    """Recreate the schema so migration tests start from a known state."""
    if DATABASE_URL is None:
        pytest.skip("TEST_DATABASE_URL is not set")
    run_migrations("downgrade", "base")
    run_migrations("upgrade", "head")
    yield
    run_migrations("downgrade", "base")


@pytest.fixture
async def engine() -> AsyncIterator[AsyncEngine]:
    assert DATABASE_URL is not None
    database_engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    try:
        async with database_engine.begin() as connection:
            await connection.execute(text("TRUNCATE TABLE price_ticks RESTART IDENTITY"))
        yield database_engine
    finally:
        await database_engine.dispose()


@pytest.fixture
async def session(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as database_session:
        try:
            yield database_session
        finally:
            await database_session.rollback()
