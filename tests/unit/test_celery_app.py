"""Celery configuration and task behaviour tests."""

from datetime import timedelta
from pathlib import Path

import pytest

from app.application.dto import CollectionResult
from app.application.errors import PriceCollectionError
from app.core.config import Settings
from app.domain.tickers import Ticker
from app.infrastructure.celery.app import create_celery_app
from app.infrastructure.celery.task_names import TaskName
from app.infrastructure.celery.tasks import _ensure_complete


def test_beat_schedule_collects_prices_every_configured_interval(tmp_path: Path) -> None:
    settings = Settings(
        database_url="postgresql+asyncpg://test:test@localhost:5432/test",
        celery_data_dir=tmp_path,
        collect_interval_seconds=60,
    )

    celery = create_celery_app(settings)

    entry = celery.conf.beat_schedule["collect-index-prices"]
    assert entry["task"] == TaskName.COLLECT_INDEX_PRICES.value
    assert entry["schedule"] == timedelta(seconds=60)


def test_filesystem_broker_directories_are_created(tmp_path: Path) -> None:
    settings = Settings(
        database_url="postgresql+asyncpg://test:test@localhost:5432/test",
        celery_data_dir=tmp_path / "celery",
        celery_broker_url="filesystem://",
    )

    celery = create_celery_app(settings)

    assert (tmp_path / "celery").is_dir()
    assert (tmp_path / "celery" / "control").is_dir()
    assert celery.conf.broker_transport_options["data_folder_in"] == str(tmp_path / "celery")


def test_collection_task_is_registered() -> None:
    from app.infrastructure.celery import tasks  # noqa: F401
    from app.infrastructure.celery.app import celery_app

    assert TaskName.COLLECT_INDEX_PRICES.value in celery_app.tasks


def test_complete_collection_does_not_raise() -> None:
    _ensure_complete(CollectionResult(saved=2, failed_tickers=()))


def test_partial_collection_raises_for_celery_retry() -> None:
    with pytest.raises(PriceCollectionError, match="eth_usd"):
        _ensure_complete(CollectionResult(saved=1, failed_tickers=(Ticker.ETH_USD,)))
