"""Celery task that collects index prices into PostgreSQL."""

import asyncio
import logging

import aiohttp
from sqlalchemy.exc import SQLAlchemyError

from app.application.dto import CollectionResult
from app.application.errors import PriceCollectionError
from app.application.services import PriceCollectionService
from app.core.config import Settings
from app.domain.tickers import Ticker
from app.infrastructure.celery.app import celery_app
from app.infrastructure.celery.task_names import TaskName
from app.infrastructure.clock import SystemClock
from app.infrastructure.db.repository import SqlAlchemyPriceRepository
from app.infrastructure.db.session import create_database_engine, create_session_factory
from app.infrastructure.deribit.client import DeribitIndexPriceClient

logger = logging.getLogger(__name__)


async def collect_prices_once(settings: Settings) -> CollectionResult:
    """Composition root for one collection run.

    Creates all resources for the run and disposes them afterwards. Task
    volumes are low (two requests per minute), so keeping the task stateless is
    preferable to holding a long-lived engine in a worker process.
    """
    engine = create_database_engine(settings)
    try:
        session_factory = create_session_factory(engine)
        timeout = aiohttp.ClientTimeout(total=settings.deribit_timeout_seconds)
        async with aiohttp.ClientSession(
            timeout=timeout,
            headers={"User-Agent": f"deribit-price-service/{settings.app_version}"},
        ) as http_session:
            provider = DeribitIndexPriceClient(
                session=http_session,
                base_url=settings.deribit_base_url,
                max_attempts=settings.deribit_max_attempts,
                retry_backoff_seconds=settings.deribit_retry_backoff_seconds,
            )
            async with session_factory() as db_session:
                service = PriceCollectionService(
                    repository=SqlAlchemyPriceRepository(db_session),
                    provider=provider,
                    clock=SystemClock(),
                    tickers=(Ticker.BTC_USD, Ticker.ETH_USD),
                )
                result = await service.collect()
                await db_session.commit()
                return result
    finally:
        await engine.dispose()


def _ensure_complete(result: CollectionResult) -> None:
    """Raise when at least one ticker was not collected.

    The caller (Celery) retries the task. The retry is safe because duplicate
    ``(ticker, timestamp)`` rows are ignored by the repository.
    """
    if not result.failed_tickers:
        logger.info("Saved %d index price(s)", result.saved)
        return

    failed = ", ".join(ticker.value for ticker in result.failed_tickers)
    logger.warning(
        "Saved %d price(s); failed tickers: %s",
        result.saved,
        failed,
    )
    raise PriceCollectionError(f"Partial index price collection failure: {failed}")


@celery_app.task(
    name=TaskName.COLLECT_INDEX_PRICES.value,
    autoretry_for=(PriceCollectionError, SQLAlchemyError),
    retry_backoff=True,
    retry_backoff_max=60,
    retry_jitter=True,
    max_retries=3,
)
def collect_index_prices() -> None:
    """Fetch and persist both index prices."""
    result = asyncio.run(collect_prices_once(Settings()))
    _ensure_complete(result)
