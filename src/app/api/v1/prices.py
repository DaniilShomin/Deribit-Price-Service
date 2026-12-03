"""Price endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.dependencies import get_price_query_service
from app.api.schemas import PageQuery, PeriodQuery, PricePageResponse, PriceTickResponse
from app.application.services import PriceQueryService
from app.domain.tickers import Ticker

prices_router = APIRouter(prefix="/prices", tags=["prices"])


@prices_router.get(
    "",
    response_model=PricePageResponse,
    summary="List stored prices for a ticker",
)
async def list_prices(
    query: Annotated[PageQuery, Query()],
    service: Annotated[PriceQueryService, Depends(get_price_query_service)],
) -> PricePageResponse:
    """Return all stored observations for ``ticker``, newest first, with pagination."""
    page = await service.list_prices(query.ticker, limit=query.limit, offset=query.offset)
    return PricePageResponse.from_page(page, limit=query.limit, offset=query.offset)


@prices_router.get(
    "/latest",
    response_model=PriceTickResponse,
    summary="Get the latest price for a ticker",
    responses={status.HTTP_404_NOT_FOUND: {"description": "No prices stored for the ticker"}},
)
async def get_latest_price(
    ticker: Annotated[Ticker, Query(description="Ticker symbol: btc_usd or eth_usd")],
    service: Annotated[PriceQueryService, Depends(get_price_query_service)],
) -> PriceTickResponse:
    """Return the most recent observation for ``ticker``."""
    tick = await service.get_latest_price(ticker)
    if tick is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No prices found for ticker '{ticker.value}'",
        )
    return PriceTickResponse.from_domain(tick)


@prices_router.get(
    "/by-date",
    response_model=PricePageResponse,
    summary="List prices for a ticker inside a UNIX timestamp range",
)
async def list_prices_by_date(
    query: Annotated[PeriodQuery, Query()],
    service: Annotated[PriceQueryService, Depends(get_price_query_service)],
) -> PricePageResponse:
    """Return observations where ``from <= timestamp <= to``.

    At least one of ``from`` or ``to`` is required. Bounds are inclusive and
    expressed as UNIX timestamps in seconds.
    """
    page = await service.list_prices_in_period(
        query.ticker,
        from_ts=query.from_ts,
        to_ts=query.to_ts,
        limit=query.limit,
        offset=query.offset,
    )
    return PricePageResponse.from_page(page, limit=query.limit, offset=query.offset)
