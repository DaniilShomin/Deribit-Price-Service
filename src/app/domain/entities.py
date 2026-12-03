"""Domain entities."""

from dataclasses import dataclass
from decimal import Decimal

from app.domain.tickers import Ticker


@dataclass(frozen=True, slots=True)
class PriceTick:
    """A single index price observation.

    ``timestamp`` is a UNIX timestamp in seconds (UTC).
    """

    ticker: Ticker
    price: Decimal
    timestamp: int

    def __post_init__(self) -> None:
        if not isinstance(self.price, Decimal):
            raise TypeError("price must be a Decimal")
        if self.price <= Decimal("0"):
            raise ValueError("price must be positive")
        if self.timestamp < 0:
            raise ValueError("timestamp must not be negative")
