"""SQLAlchemy ORM models."""

from decimal import Decimal
from enum import Enum as PythonEnum

from sqlalchemy import BigInteger, CheckConstraint, Enum, Numeric, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.tickers import Ticker
from app.infrastructure.db.base import Base


def _ticker_values(enum_type: type[PythonEnum]) -> list[str]:
    return [str(member.value) for member in enum_type]


class PriceTickModel(Base):
    """Stored index price observation."""

    __tablename__ = "price_ticks"
    __table_args__ = (
        CheckConstraint("price > 0", name="ck_price_ticks_price_positive"),
        CheckConstraint(
            "timestamp >= 0",
            name="ck_price_ticks_timestamp_non_negative",
        ),
        UniqueConstraint(
            "ticker",
            "timestamp",
            name="uq_price_ticks_ticker_timestamp",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    ticker: Mapped[Ticker] = mapped_column(
        Enum(
            Ticker,
            name="ticker",
            native_enum=False,
            length=16,
            create_constraint=True,
            values_callable=_ticker_values,
        ),
        nullable=False,
    )
    price: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    timestamp: Mapped[int] = mapped_column(BigInteger, nullable=False)
