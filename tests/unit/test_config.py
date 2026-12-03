"""Configuration validation tests."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_deribit_base_url_is_normalized() -> None:
    settings = Settings(
        database_url="postgresql+asyncpg://test:test@localhost:5432/test",
        deribit_base_url="https://www.deribit.com/api/v2/",
    )

    assert settings.deribit_base_url == "https://www.deribit.com/api/v2"


@pytest.mark.parametrize(
    "database_url",
    [
        "postgresql://test:test@localhost:5432/test",
        "sqlite+aiosqlite:///test.db",
        "mysql://test:test@localhost/test",
    ],
)
def test_database_url_must_use_asyncpg(database_url: str) -> None:
    with pytest.raises(ValidationError, match="postgresql\\+asyncpg"):
        Settings(database_url=database_url)


@pytest.mark.parametrize("base_url", ["deribit.com", ""])
def test_deribit_base_url_must_be_http(base_url: str) -> None:
    with pytest.raises(ValidationError, match="HTTP"):
        Settings(
            database_url="postgresql+asyncpg://test:test@localhost:5432/test",
            deribit_base_url=base_url,
        )


def test_celery_broker_url_must_not_be_empty() -> None:
    with pytest.raises(ValidationError, match="must not be empty"):
        Settings(
            database_url="postgresql+asyncpg://test:test@localhost:5432/test",
            celery_broker_url=" ",
        )


@pytest.mark.parametrize(
    "field",
    [
        "database_connect_timeout_seconds",
        "database_command_timeout_seconds",
        "deribit_timeout_seconds",
        "deribit_max_retry_after_seconds",
    ],
)
def test_timeout_settings_must_be_finite(field: str) -> None:
    with pytest.raises(ValidationError, match="finite"):
        Settings(
            database_url="postgresql+asyncpg://test:test@localhost:5432/test",
            **{field: float("inf")},
        )


def test_retry_backoff_must_be_finite() -> None:
    with pytest.raises(ValidationError, match="finite"):
        Settings(
            database_url="postgresql+asyncpg://test:test@localhost:5432/test",
            deribit_retry_backoff_seconds=float("inf"),
        )


def test_rate_limit_max_keys_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        Settings(
            database_url="postgresql+asyncpg://test:test@localhost:5432/test",
            api_rate_limit_max_keys=0,
        )


def test_rate_limit_window_has_an_upper_bound() -> None:
    with pytest.raises(ValidationError):
        Settings(
            database_url="postgresql+asyncpg://test:test@localhost:5432/test",
            api_rate_limit_window_seconds=86_401,
        )
