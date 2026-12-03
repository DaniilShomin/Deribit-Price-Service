"""Application configuration loaded from environment variables."""

import math
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings.

    Every value can be overridden with an ``APP_`` prefixed environment
    variable, for example ``APP_DATABASE_URL``.
    """

    model_config = SettingsConfigDict(
        env_prefix="APP_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Deribit Price Service"
    app_version: str = "1.0.0"
    environment: Literal["local", "staging", "production", "test"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    log_format: Literal["console", "json"] = "console"

    api_rate_limit_enabled: bool = True
    api_rate_limit_requests: int = Field(default=60, ge=1)
    api_rate_limit_window_seconds: float = Field(default=60.0, gt=0, le=86_400)
    api_rate_limit_max_keys: int = Field(default=10_000, ge=1, le=1_000_000)

    database_url: str = (
        "postgresql+asyncpg://price_service:price_service@localhost:5432/price_service"
    )
    database_echo: bool = False
    database_pool_size: int = Field(default=5, ge=1)
    database_max_overflow: int = Field(default=5, ge=0)
    database_connect_timeout_seconds: float = Field(default=5.0, gt=0)
    database_command_timeout_seconds: float = Field(default=5.0, gt=0)

    deribit_base_url: str = "https://www.deribit.com/api/v2"
    deribit_timeout_seconds: float = Field(default=10.0, gt=0)
    deribit_max_attempts: int = Field(default=3, ge=1, le=10)
    deribit_retry_backoff_seconds: float = Field(default=0.5, ge=0)
    deribit_max_retry_after_seconds: float = Field(default=30.0, gt=0)

    celery_broker_url: str = "filesystem://"
    celery_data_dir: Path = Path(".celery")
    collect_interval_seconds: int = Field(default=60, ge=1)

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        if not value.startswith("postgresql+asyncpg://"):
            raise ValueError("database_url must start with 'postgresql+asyncpg://'")
        return value

    @field_validator("deribit_base_url")
    @classmethod
    def validate_deribit_base_url(cls, value: str) -> str:
        normalized = value.rstrip("/")
        if not normalized.startswith(("http://", "https://")):
            raise ValueError("deribit_base_url must be an HTTP(S) URL")
        return normalized

    @field_validator("celery_broker_url")
    @classmethod
    def validate_celery_broker_url(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("celery_broker_url must not be empty")
        return value

    @field_validator(
        "api_rate_limit_window_seconds",
        "database_connect_timeout_seconds",
        "database_command_timeout_seconds",
        "deribit_timeout_seconds",
        "deribit_max_retry_after_seconds",
    )
    @classmethod
    def validate_finite_positive(cls, value: float) -> float:
        if not math.isfinite(value) or value <= 0:
            raise ValueError("value must be a finite positive number")
        return value

    @field_validator("deribit_retry_backoff_seconds")
    @classmethod
    def validate_finite_non_negative(cls, value: float) -> float:
        if not math.isfinite(value) or value < 0:
            raise ValueError("value must be a finite non-negative number")
        return value
