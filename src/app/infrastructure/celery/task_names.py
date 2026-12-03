"""Celery task names shared by producers and consumers."""

from enum import StrEnum


class TaskName(StrEnum):
    """Names of background tasks registered in Celery."""

    COLLECT_INDEX_PRICES = "prices.collect_index_prices"
