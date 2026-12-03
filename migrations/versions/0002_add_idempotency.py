"""Make ticker/timestamp unique and reject negative timestamps.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-03
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Keep the oldest row for every exact duplicate created by at-least-once
    # task delivery before the constraint existed.
    op.execute(
        """
        DELETE FROM price_ticks AS older
        USING price_ticks AS newer
        WHERE older.id > newer.id
          AND older.ticker = newer.ticker
          AND older.timestamp = newer.timestamp
        """
    )
    op.create_unique_constraint(
        "uq_price_ticks_ticker_timestamp",
        "price_ticks",
        ["ticker", "timestamp"],
    )
    # The unique constraint provides an equivalent index for lookups by ticker.
    op.drop_index("ix_price_ticks_ticker_timestamp", table_name="price_ticks")
    # Older schemas had no lower bound. Such rows cannot satisfy the domain
    # invariant, so remove them before validating the new constraint.
    op.execute("DELETE FROM price_ticks WHERE timestamp < 0")
    op.create_check_constraint(
        "ck_price_ticks_timestamp_non_negative",
        "price_ticks",
        "timestamp >= 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_price_ticks_timestamp_non_negative",
        "price_ticks",
        type_="check",
    )
    op.create_index(
        "ix_price_ticks_ticker_timestamp",
        "price_ticks",
        ["ticker", "timestamp"],
    )
    op.drop_constraint(
        "uq_price_ticks_ticker_timestamp",
        "price_ticks",
        type_="unique",
    )
