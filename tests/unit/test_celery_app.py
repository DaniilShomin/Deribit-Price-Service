"""Celery configuration and task behaviour tests."""

import weakref
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from celery.signals import setup_logging
from sqlalchemy.exc import SQLAlchemyError

from app.application.dto import CollectionResult
from app.application.errors import PriceCollectionError
from app.core.config import Settings
from app.domain.tickers import Ticker
from app.infrastructure.celery import tasks
from app.infrastructure.celery.app import (
    _configure_celery_logging,
    create_celery_app,
    ensure_filesystem_directories,
)
from app.infrastructure.celery.task_names import TaskName
from app.infrastructure.celery.tasks import (
    _retry_countdown,
    _selected_tickers,
    collect_index_prices,
)


class RetryRequestedError(Exception):
    """Raised by the fake task.retry to stop execution in tests."""


def _capture_retry(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    def fake_retry(**kwargs: Any) -> None:
        captured.update(kwargs)
        raise RetryRequestedError

    monkeypatch.setattr(collect_index_prices, "retry", fake_retry)
    return captured


def _install_fake_collection(
    monkeypatch: pytest.MonkeyPatch,
    outcome: CollectionResult | Exception,
) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    async def fake_collect(
        settings: Settings,
        *,
        tickers: tuple[Ticker, ...],
        clock: Any,
    ) -> CollectionResult:
        calls.append({"tickers": tuple(tickers), "clock": clock})
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(tasks, "collect_prices_once", fake_collect)
    return calls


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


def test_filesystem_broker_options_point_to_configured_directory(tmp_path: Path) -> None:
    settings = Settings(
        database_url="postgresql+asyncpg://test:test@localhost:5432/test",
        celery_data_dir=tmp_path / "celery",
        celery_broker_url="filesystem://",
    )

    celery = create_celery_app(settings)

    assert not (tmp_path / "celery").exists()
    assert celery.conf.broker_transport_options["data_folder_in"] == str(tmp_path / "celery")


def test_filesystem_directories_are_created_explicitly(tmp_path: Path) -> None:
    settings = Settings(
        database_url="postgresql+asyncpg://test:test@localhost:5432/test",
        celery_data_dir=tmp_path / "celery",
        celery_broker_url="filesystem://",
    )

    ensure_filesystem_directories(settings)

    assert (tmp_path / "celery" / "control").is_dir()


def test_collection_task_is_registered() -> None:
    from app.infrastructure.celery.app import celery_app

    assert TaskName.COLLECT_INDEX_PRICES.value in celery_app.tasks


def test_celery_logging_signal_is_connected() -> None:
    assert any(
        isinstance(receiver, weakref.ReferenceType) and receiver() is _configure_celery_logging
        for _, receiver in setup_logging.receivers
    )


def test_retry_backoff_is_exponential_and_capped() -> None:
    assert [_retry_countdown(attempt) for attempt in range(8)] == [1, 2, 4, 8, 16, 32, 60, 60]
    assert _retry_countdown(0, 30) == 30
    assert _retry_countdown(0, 120) == 60


def test_selected_tickers_default_to_the_full_set() -> None:
    assert _selected_tickers(None) == (Ticker.BTC_USD, Ticker.ETH_USD)
    assert _selected_tickers(["eth_usd"]) == (Ticker.ETH_USD,)


def test_complete_collection_does_not_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install_fake_collection(
        monkeypatch,
        CollectionResult(saved=2, failed_tickers=()),
    )
    _capture_retry(monkeypatch)

    collect_index_prices.run(timestamp=1_700_000_123)

    assert calls[0]["tickers"] == (Ticker.BTC_USD, Ticker.ETH_USD)
    assert calls[0]["clock"].unix_timestamp() == 1_700_000_123


def test_retry_run_collects_only_the_requested_ticker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _install_fake_collection(
        monkeypatch,
        CollectionResult(saved=1, failed_tickers=()),
    )
    _capture_retry(monkeypatch)

    collect_index_prices.run(tickers=["eth_usd"], timestamp=1_700_000_123)

    assert calls[0]["tickers"] == (Ticker.ETH_USD,)
    assert calls[0]["clock"].unix_timestamp() == 1_700_000_123


def test_partial_failure_retries_only_failed_tickers_at_original_timestamp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _install_fake_collection(
        monkeypatch,
        CollectionResult(saved=1, failed_tickers=(Ticker.ETH_USD,)),
    )
    captured = _capture_retry(monkeypatch)

    with pytest.raises(RetryRequestedError):
        collect_index_prices.run(timestamp=1_700_000_123)

    assert calls[0]["tickers"] == (Ticker.BTC_USD, Ticker.ETH_USD)
    assert calls[0]["clock"].unix_timestamp() == 1_700_000_123
    assert captured["args"] == [["eth_usd"], 1_700_000_123]
    assert captured["countdown"] == 1
    assert isinstance(captured["exc"], PriceCollectionError)


def test_permanent_total_failure_is_not_retried(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _install_fake_collection(
        monkeypatch,
        PriceCollectionError("bad request", retryable=False),
    )
    captured = _capture_retry(monkeypatch)

    collect_index_prices.run(tickers=["eth_usd"], timestamp=1_700_000_123)

    assert captured == {}
    assert "Collection failed permanently" in caplog.text


def test_permanent_partial_failure_is_not_retried(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _install_fake_collection(
        monkeypatch,
        CollectionResult(
            saved=1,
            failed_tickers=(Ticker.ETH_USD,),
            retryable=False,
        ),
    )
    captured = _capture_retry(monkeypatch)

    collect_index_prices.run(timestamp=1_700_000_123)

    assert captured == {}
    assert "Collection partially failed permanently" in caplog.text


def test_total_failure_retries_the_same_request(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install_fake_collection(
        monkeypatch,
        PriceCollectionError("Could not fetch any index price"),
    )
    captured = _capture_retry(monkeypatch)

    with pytest.raises(RetryRequestedError):
        collect_index_prices.run(tickers=["eth_usd"], timestamp=1_700_000_123)

    assert calls[0]["tickers"] == (Ticker.ETH_USD,)
    assert captured["args"] == [["eth_usd"], 1_700_000_123]


def test_database_failure_is_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_collection(
        monkeypatch,
        SQLAlchemyError("database is down"),
    )
    captured = _capture_retry(monkeypatch)

    with pytest.raises(RetryRequestedError):
        collect_index_prices.run(timestamp=1_700_000_123)

    assert captured["args"] == [["btc_usd", "eth_usd"], 1_700_000_123]
    assert isinstance(captured["exc"], SQLAlchemyError)


def test_os_error_is_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_collection(
        monkeypatch,
        ConnectionRefusedError(111, "connection refused"),
    )
    captured = _capture_retry(monkeypatch)

    with pytest.raises(RetryRequestedError):
        collect_index_prices.run(timestamp=1_700_000_123)

    assert captured["countdown"] == 1
    assert isinstance(captured["exc"], OSError)


def test_total_failure_uses_retry_after_for_countdown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_collection(
        monkeypatch,
        PriceCollectionError("rate limited", retry_after_seconds=30),
    )
    captured = _capture_retry(monkeypatch)

    with pytest.raises(RetryRequestedError):
        collect_index_prices.run(timestamp=1_700_000_123)

    assert captured["countdown"] == 30
    assert captured["exc"].retry_after_seconds == 30


def test_partial_failure_uses_retry_after_for_countdown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_collection(
        monkeypatch,
        CollectionResult(
            saved=1,
            failed_tickers=(Ticker.ETH_USD,),
            retry_after_seconds=30,
        ),
    )
    captured = _capture_retry(monkeypatch)

    with pytest.raises(RetryRequestedError):
        collect_index_prices.run(timestamp=1_700_000_123)

    assert captured["countdown"] == 30
    assert captured["args"] == [["eth_usd"], 1_700_000_123]
