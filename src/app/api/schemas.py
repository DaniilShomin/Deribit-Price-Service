"""FastAPI request/response schemas."""

from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator

from app.application.dto import PricePage
from app.domain.entities import MAX_UNIX_TIMESTAMP, PriceTick
from app.domain.tickers import Ticker

# asyncpg encodes Python integers as signed 64-bit values. Reject larger input
# at the API boundary instead of letting it become a database OverflowError.
_MAX_SIGNED_BIGINT = MAX_UNIX_TIMESTAMP


class PageQuery(BaseModel):
    """Common query parameters for paginated price endpoints."""

    ticker: Ticker = Field(description="Ticker symbol: btc_usd or eth_usd")
    limit: int = Field(default=100, ge=1, le=1000, description="Page size")
    offset: int = Field(
        default=0,
        ge=0,
        le=_MAX_SIGNED_BIGINT,
        description="Number of rows to skip",
    )


class PeriodQuery(PageQuery):
    """Query parameters for the date-filtered price endpoint.

    ``from`` and ``to`` are inclusive UNIX timestamps in seconds. At least one
    bound must be provided.
    """

    from_ts: int | None = Field(
        default=None,
        alias="from",
        ge=0,
        le=MAX_UNIX_TIMESTAMP,
        description="Inclusive lower bound, UNIX timestamp in seconds",
    )
    to_ts: int | None = Field(
        default=None,
        alias="to",
        ge=0,
        le=MAX_UNIX_TIMESTAMP,
        description="Inclusive upper bound, UNIX timestamp in seconds",
    )

    @model_validator(mode="after")
    def validate_period(self) -> Self:
        if self.from_ts is None and self.to_ts is None:
            raise ValueError("At least one of 'from' or 'to' must be provided")
        if self.from_ts is not None and self.to_ts is not None and self.from_ts > self.to_ts:
            raise ValueError("'from' must be less than or equal to 'to'")
        return self


class PriceTickResponse(BaseModel):
    """A stored price observation."""

    ticker: Ticker
    price: float = Field(gt=0, description="Index price in USD")
    timestamp: int = Field(
        ge=0,
        le=MAX_UNIX_TIMESTAMP,
        description="UNIX timestamp in seconds (UTC)",
    )

    @classmethod
    def from_domain(cls, tick: PriceTick) -> Self:
        return cls(
            ticker=tick.ticker,
            price=float(tick.price),
            timestamp=tick.timestamp,
        )


class PricePageResponse(BaseModel):
    """Paginated list of price observations."""

    items: list[PriceTickResponse]
    total: int = Field(ge=0, description="Total number of matching rows")
    limit: int = Field(ge=1, le=1000)
    offset: int = Field(ge=0)

    @classmethod
    def from_page(cls, page: PricePage, *, limit: int, offset: int) -> Self:
        return cls(
            items=[PriceTickResponse.from_domain(tick) for tick in page.items],
            total=page.total,
            limit=limit,
            offset=offset,
        )


class HealthResponse(BaseModel):
    """Health check result."""

    status: Literal["ok"]
