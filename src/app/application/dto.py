"""Application-level data transfer objects."""

from dataclasses import dataclass

from app.domain.entities import PriceTick
from app.domain.tickers import Ticker


@dataclass(frozen=True, slots=True)
class PricePage:
    """One page of price ticks plus the total number of matching rows."""

    items: tuple[PriceTick, ...]
    total: int


@dataclass(frozen=True, slots=True)
class CollectionResult:
    """Outcome of one price collection run."""

    saved: int
    failed_tickers: tuple[Ticker, ...]
    retry_after_seconds: float | None = None
    retryable: bool = True
