"""Celery configuration tests."""

from datetime import timedelta
from pathlib import Path

from app.core.config import Settings
from app.infrastructure.celery.app import create_celery_app
from app.infrastructure.celery.task_names import TaskName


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
