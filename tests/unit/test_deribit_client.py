"""Tests for the aiohttp Deribit client."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from decimal import Decimal

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from app.domain.tickers import Ticker
from app.infrastructure.deribit.client import DeribitClientError, DeribitIndexPriceClient

Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]


@asynccontextmanager
async def _deribit_server(handler: Handler) -> AsyncIterator[TestClient]:
    application = web.Application()
    application.router.add_get("/api/v2/public/get_index_price", handler)
    server = TestServer(application)
    client = TestClient(server)
    await client.start_server()
    try:
        yield client
    finally:
        await client.close()


async def test_get_index_price_returns_decimal() -> None:
    async def handler(request: web.Request) -> web.Response:
        assert request.query["index_name"] == "btc_usd"
        return web.json_response({"jsonrpc": "2.0", "result": {"index_price": 54358.74}})

    async with _deribit_server(handler) as server, aiohttp.ClientSession() as session:
        client = DeribitIndexPriceClient(
            session=session,
            base_url=str(server.make_url("/api/v2")),
        )
        price = await client.get_index_price(Ticker.BTC_USD)

    assert price == Decimal("54358.74")


async def test_get_index_price_retries_transient_failures() -> None:
    attempts = 0

    async def handler(request: web.Request) -> web.Response:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            return web.json_response({"error": "temporary"}, status=503)
        return web.json_response({"result": {"index_price": 1619.59}})

    async with _deribit_server(handler) as server, aiohttp.ClientSession() as session:
        client = DeribitIndexPriceClient(
            session=session,
            base_url=str(server.make_url("/api/v2")),
            max_attempts=3,
            retry_backoff_seconds=0,
        )
        price = await client.get_index_price(Ticker.ETH_USD)

    assert price == Decimal("1619.59")
    assert attempts == 3


async def test_get_index_price_raises_after_all_attempts() -> None:
    attempts = 0

    async def handler(request: web.Request) -> web.Response:
        nonlocal attempts
        attempts += 1
        return web.json_response({"error": "unavailable"}, status=503)

    async with _deribit_server(handler) as server, aiohttp.ClientSession() as session:
        client = DeribitIndexPriceClient(
            session=session,
            base_url=str(server.make_url("/api/v2")),
            max_attempts=2,
            retry_backoff_seconds=0,
        )
        with pytest.raises(DeribitClientError, match="after 2 attempt"):
            await client.get_index_price(Ticker.BTC_USD)

    assert attempts == 2


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"result": {}},
        {"result": {"index_price": None}},
        {"result": {"index_price": "not-a-number"}},
        {"result": {"index_price": "NaN"}},
        {"result": {"index_price": "Infinity"}},
        {"result": {"index_price": "-Infinity"}},
        {"result": {"index_price": 0}},
        {"error": {"code": 10001, "message": "bad request"}},
    ],
)
async def test_get_index_price_rejects_invalid_payload(payload: dict[str, object]) -> None:
    async def handler(request: web.Request) -> web.Response:
        return web.json_response(payload)

    async with _deribit_server(handler) as server, aiohttp.ClientSession() as session:
        client = DeribitIndexPriceClient(
            session=session,
            base_url=str(server.make_url("/api/v2")),
            max_attempts=1,
        )
        with pytest.raises(DeribitClientError):
            await client.get_index_price(Ticker.BTC_USD)
