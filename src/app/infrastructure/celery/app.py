"""Celery application factory and configuration."""

from datetime import timedelta
from pathlib import Path

from celery import Celery
from celery.signals import setup_logging

from app.core.config import Settings
from app.core.logging import configure_logging
from app.infrastructure.celery.task_names import TaskName


@setup_logging.connect
def _configure_celery_logging(**_kwargs: object) -> None:
    """Use the application's formatter instead of Celery's default one."""
    settings = Settings()
    configure_logging(settings.log_level, settings.log_format)


def _filesystem_transport_options(data_dir: Path) -> dict[str, object]:
    """Build options for the single-host filesystem broker.

    Producer (beat) and consumer (worker) share one directory. This keeps the
    deployment at two containers (application and database) as required by the
    assignment. For a production deployment use Redis or RabbitMQ instead.
    """
    return {
        "data_folder_in": str(data_dir),
        "data_folder_out": str(data_dir),
        "control_folder": str(data_dir / "control"),
        "store_processed": False,
    }


def ensure_filesystem_directories(settings: Settings) -> None:
    """Create broker directories for the processes that actually use them.

    Importing the Celery application must not touch the filesystem: tests and
    read-only CLI commands should be able to import it anywhere. The container
    entrypoint and local Make targets call this function explicitly instead.
    """
    if not settings.celery_broker_url.startswith("filesystem://"):
        return
    data_dir = settings.celery_data_dir
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "control").mkdir(parents=True, exist_ok=True)


def create_celery_app(settings: Settings) -> Celery:
    """Create and configure a Celery application."""
    celery = Celery("deribit-price-service", broker=settings.celery_broker_url)
    celery.conf.update(
        broker_connection_retry_on_startup=True,
        task_ignore_result=True,
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="UTC",
        enable_utc=True,
        task_acks_late=True,
        worker_prefetch_multiplier=1,
        worker_max_tasks_per_child=1000,
        beat_schedule={
            "collect-index-prices": {
                "task": TaskName.COLLECT_INDEX_PRICES.value,
                "schedule": timedelta(seconds=settings.collect_interval_seconds),
                "options": {"expires": settings.collect_interval_seconds},
            }
        },
    )

    if settings.celery_broker_url.startswith("filesystem://"):
        celery.conf.broker_transport_options = _filesystem_transport_options(
            settings.celery_data_dir
        )

    return celery


# Required by the Celery CLI (``-A app.infrastructure.celery:celery_app``).
celery_app = create_celery_app(Settings())
