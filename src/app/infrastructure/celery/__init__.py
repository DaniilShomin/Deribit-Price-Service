"""Celery application entrypoint.

The module-level application instance is required by the Celery CLI. It is the
only framework-owned singleton; all business dependencies are still created by
the task per run.
"""

from app.infrastructure.celery import tasks
from app.infrastructure.celery.app import celery_app

__all__ = ["celery_app", "tasks"]
