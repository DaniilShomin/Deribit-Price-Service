"""Helpers for optional PostgreSQL integration tests."""

import argparse
import os
from pathlib import Path

from alembic import command
from alembic.config import Config

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


def require_database_url() -> str:
    """Return the test DSN or skip the calling test module."""
    if not DATABASE_URL:
        raise RuntimeError("TEST_DATABASE_URL is not set")
    return DATABASE_URL


def _alembic_config() -> Config:
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    # migrations/env.py reads the DSN from Alembic's ``-x db_url=...`` argument.
    config.cmd_opts = argparse.Namespace(x=[f"db_url={require_database_url()}"])
    return config


def run_migrations(direction: str, revision: str) -> None:
    """Apply Alembic migrations against the disposable test database."""
    config = _alembic_config()
    if direction == "upgrade":
        command.upgrade(config, revision)
    elif direction == "downgrade":
        command.downgrade(config, revision)
    else:
        raise ValueError(f"unknown migration direction: {direction}")
