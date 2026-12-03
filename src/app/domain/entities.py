"""Domain entities."""

from dataclasses import dataclass
from decimal import Decimal

from app.domain.tickers import Ticker

# A signed 64-bit UNIX timestamp; also the range of PostgreSQL BIGINT.
MAX_UNIX_TIMESTAMP = 9_223_372_036_854_775_807


@dataclass(frozen=True, slots=True)
class PriceTick:
    """A single index price observation.

    ``timestamp`` is a UNIX timestamp in seconds (UTC).
    """

    ticker: Ticker
    price: Decimal
    timestamp: int

    def __post_init__(self) -> None:
        if not isinstance(self.ticker, Ticker):
            raise TypeError("ticker must be a Ticker")
        if not isinstance(self.price, Decimal):
            raise TypeError("price must be a Decimal")
        if not self.price.is_finite():
            raise ValueError("price must be finite")
        if self.price <= Decimal("0"):
            raise ValueError("price must be positive")
        if isinstance(self.timestamp, bool) or not isinstance(self.timestamp, int):
            raise TypeError("timestamp must be an integer")
        if not 0 <= self.timestamp <= MAX_UNIX_TIMESTAMP:
            raise ValueError(f"timestamp must be between 0 and {MAX_UNIX_TIMESTAMP}")
