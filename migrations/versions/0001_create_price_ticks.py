"""Create price_ticks table.

Revision ID: 0001
Revises:
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "price_ticks",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column(
            "ticker",
            sa.Enum(
                "btc_usd",
                "eth_usd",
                name="ticker",
                native_enum=False,
                length=16,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("price", sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column("timestamp", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("price > 0", name="ck_price_ticks_price_positive"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_price_ticks_ticker_timestamp",
        "price_ticks",
        ["ticker", "timestamp"],
    )


def downgrade() -> None:
    op.drop_index("ix_price_ticks_ticker_timestamp", table_name="price_ticks")
    op.drop_table("price_ticks")
