"""Celery task that collects index prices into PostgreSQL."""

import asyncio
import logging
import math
import time
from collections.abc import Sequence

import aiohttp
from sqlalchemy.exc import SQLAlchemyError

from app.application.dto import CollectionResult
from app.application.errors import PriceCollectionError
from app.application.ports import Clock
from app.application.services import PriceCollectionService
from app.core.config import Settings
from app.core.logging import bind_task_id
from app.domain.tickers import Ticker
from app.infrastructure.celery.app import celery_app
from app.infrastructure.celery.task_names import TaskName
from app.infrastructure.clock import FixedClock, SystemClock
from app.infrastructure.db.repository import SqlAlchemyPriceRepository
from app.infrastructure.db.session import create_database_engine, create_session_factory
from app.infrastructure.deribit.client import DeribitIndexPriceClient

logger = logging.getLogger(__name__)

DEFAULT_TICKERS: tuple[Ticker, ...] = (Ticker.BTC_USD, Ticker.ETH_USD)
MAX_RETRY_COUNTDOWN_SECONDS = 60


async def collect_prices_once(
    settings: Settings,
    *,
    tickers: Sequence[Ticker] = DEFAULT_TICKERS,
    clock: Clock | None = None,
) -> CollectionResult:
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
                max_retry_after_seconds=settings.deribit_max_retry_after_seconds,
            )
            async with session_factory() as db_session:
                service = PriceCollectionService(
                    repository=SqlAlchemyPriceRepository(db_session),
                    provider=provider,
                    clock=clock or SystemClock(),
                    tickers=tickers,
                )
                result = await service.collect()
                await db_session.commit()
                return result
    finally:
        await engine.dispose()


def _selected_tickers(values: list[str] | None) -> tuple[Ticker, ...]:
    """Return the tickers for this run, defaulting to the full set."""
    if values is None:
        return DEFAULT_TICKERS
    return tuple(Ticker(value) for value in values)


def _retry_countdown(retries: int, retry_after_seconds: float | None = None) -> int:
    """Exponential backoff between attempts, capped at one minute.

    A provider's Retry-After hint raises the delay, but the cap keeps one
    rate-limited request from blocking the worker indefinitely.
    """
    delay = float(2**retries)
    if retry_after_seconds is not None and math.isfinite(retry_after_seconds):
        delay = max(delay, retry_after_seconds)
    return min(math.ceil(delay), MAX_RETRY_COUNTDOWN_SECONDS)


def _elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 2)


@celery_app.task(
    bind=True,
    name=TaskName.COLLECT_INDEX_PRICES.value,
    max_retries=3,
)
def collect_index_prices(
    self,
    tickers: list[str] | None = None,
    timestamp: int | None = None,
) -> None:
    """Fetch and persist index prices.

    A retry receives only the failed tickers and the timestamp of the original
    run, so a permanently failing ticker does not create extra samples for the
    tickers that already succeeded.
    """
    selected = _selected_tickers(tickers)
    collected_at = timestamp if timestamp is not None else SystemClock().unix_timestamp()
    task_id = str(self.request.id or "direct")
    attempt = self.request.retries + 1
    started = time.perf_counter()
    ticker_values = [ticker.value for ticker in selected]

    with bind_task_id(task_id):
        logger.info(
            "Collection started",
            extra={
                "tickers": ticker_values,
                "timestamp": collected_at,
                "attempt": attempt,
            },
        )
        try:
            result = asyncio.run(
                collect_prices_once(
                    Settings(),
                    tickers=selected,
                    clock=FixedClock(collected_at),
                )
            )
        except (PriceCollectionError, SQLAlchemyError, OSError) as exc:
            retry_after = getattr(exc, "retry_after_seconds", None)
            retryable = getattr(exc, "retryable", True) is not False
            error_context = {
                "tickers": ticker_values,
                "timestamp": collected_at,
                "attempt": attempt,
                "duration_ms": _elapsed_ms(started),
                "retry_after": retry_after,
                "error": str(exc),
                "error_type": type(exc).__name__,
            }
            if not retryable:
                logger.error(
                    "Collection failed permanently: %s",
                    exc,
                    extra=error_context,
                    exc_info=isinstance(exc, SQLAlchemyError),
                )
                return
            countdown = _retry_countdown(self.request.retries, retry_after)
            logger.warning(
                "Collection failed; scheduling retry: %s",
                exc,
                extra=error_context,
                exc_info=isinstance(exc, SQLAlchemyError),
            )
            raise self.retry(
                exc=exc,
                args=[[ticker.value for ticker in selected], collected_at],
                countdown=countdown,
            ) from exc

        if result.failed_tickers:
            failed = [ticker.value for ticker in result.failed_tickers]
            retry_after = result.retry_after_seconds
            retryable = getattr(result, "retryable", True) is not False
            result_context = {
                "saved": result.saved,
                "failed": failed,
                "tickers": ticker_values,
                "timestamp": collected_at,
                "attempt": attempt,
                "duration_ms": _elapsed_ms(started),
                "retry_after": retry_after,
            }
            if not retryable:
                logger.error(
                    "Collection partially failed permanently",
                    extra=result_context,
                )
                return
            countdown = _retry_countdown(self.request.retries, retry_after)
            logger.warning(
                "Collection partially failed; retrying failed tickers",
                extra=result_context,
            )
            raise self.retry(
                exc=PriceCollectionError(
                    f"Partial index price collection failure: {', '.join(failed)}",
                    retry_after_seconds=retry_after,
                ),
                args=[failed, collected_at],
                countdown=countdown,
            )

        logger.info(
            "Collection finished",
            extra={
                "saved": result.saved,
                "tickers": ticker_values,
                "timestamp": collected_at,
                "attempt": attempt,
                "duration_ms": _elapsed_ms(started),
            },
        )
