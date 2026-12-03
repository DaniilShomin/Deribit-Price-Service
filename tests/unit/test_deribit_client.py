"""Tests for the aiohttp Deribit client."""

import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from email.utils import formatdate

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from app.domain.tickers import Ticker
from app.infrastructure.deribit.client import (
    DeribitClientError,
    DeribitIndexPriceClient,
    DeribitRateLimitError,
    _parse_retry_after,
)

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


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_attempts": 0},
        {"retry_backoff_seconds": -1},
        {"max_retry_after_seconds": 0},
    ],
)
def test_constructor_rejects_invalid_configuration(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        DeribitIndexPriceClient(
            session=object(),  # type: ignore[arg-type]
            base_url="http://localhost",
            **kwargs,
        )


async def test_invalid_json_is_wrapped() -> None:
    async def handler(request: web.Request) -> web.Response:
        return web.Response(text="{", content_type="application/json")

    async with _deribit_server(handler) as server, aiohttp.ClientSession() as session:
        client = DeribitIndexPriceClient(
            session=session,
            base_url=str(server.make_url("/api/v2")),
            max_attempts=1,
        )
        with pytest.raises(DeribitClientError):
            await client.get_index_price(Ticker.BTC_USD)


async def test_non_mapping_payload_is_rejected() -> None:
    async def handler(request: web.Request) -> web.Response:
        return web.json_response([])

    async with _deribit_server(handler) as server, aiohttp.ClientSession() as session:
        client = DeribitIndexPriceClient(
            session=session,
            base_url=str(server.make_url("/api/v2")),
            max_attempts=1,
        )
        with pytest.raises(DeribitClientError):
            await client.get_index_price(Ticker.BTC_USD)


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


async def test_rate_limit_response_is_retried() -> None:
    attempts = 0

    async def handler(request: web.Request) -> web.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return web.Response(status=429, headers={"Retry-After": "0"}, text="slow down")
        return web.json_response({"result": {"index_price": 1619.59}})

    async with _deribit_server(handler) as server, aiohttp.ClientSession() as session:
        client = DeribitIndexPriceClient(
            session=session,
            base_url=str(server.make_url("/api/v2")),
            max_attempts=2,
            retry_backoff_seconds=0,
            max_retry_after_seconds=1,
        )
        price = await client.get_index_price(Ticker.ETH_USD)

    assert price == Decimal("1619.59")
    assert attempts == 2


async def test_rate_limit_error_preserves_retry_after() -> None:
    async def handler(request: web.Request) -> web.Response:
        return web.Response(status=429, headers={"Retry-After": "7"}, text="slow down")

    async with _deribit_server(handler) as server, aiohttp.ClientSession() as session:
        client = DeribitIndexPriceClient(
            session=session,
            base_url=str(server.make_url("/api/v2")),
            max_attempts=1,
        )
        with pytest.raises(DeribitRateLimitError) as error:
            await client.get_index_price(Ticker.BTC_USD)

    assert error.value.retry_after == 7.0


async def test_server_error_preserves_retry_after() -> None:
    async def handler(request: web.Request) -> web.Response:
        return web.Response(status=503, headers={"Retry-After": "7"}, text="maintenance")

    async with _deribit_server(handler) as server, aiohttp.ClientSession() as session:
        client = DeribitIndexPriceClient(
            session=session,
            base_url=str(server.make_url("/api/v2")),
            max_attempts=1,
        )
        with pytest.raises(DeribitClientError) as error:
            await client.get_index_price(Ticker.BTC_USD)

    assert error.value.retry_after == 7.0


async def test_non_retryable_4xx_is_not_retried() -> None:
    attempts = 0

    async def handler(request: web.Request) -> web.Response:
        nonlocal attempts
        attempts += 1
        return web.json_response({"error": "bad request"}, status=400)

    async with _deribit_server(handler) as server, aiohttp.ClientSession() as session:
        client = DeribitIndexPriceClient(
            session=session,
            base_url=str(server.make_url("/api/v2")),
            max_attempts=3,
            retry_backoff_seconds=0,
        )
        with pytest.raises(DeribitClientError, match="after 1 attempt"):
            await client.get_index_price(Ticker.BTC_USD)

    assert attempts == 1


async def test_retry_after_is_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    delays: list[float] = []
    attempts = 0

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)

    async def handler(request: web.Request) -> web.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return web.Response(status=429, headers={"Retry-After": "100"}, text="slow down")
        return web.json_response({"result": {"index_price": 1619.59}})

    monkeypatch.setattr("app.infrastructure.deribit.client.asyncio.sleep", fake_sleep)
    async with _deribit_server(handler) as server, aiohttp.ClientSession() as session:
        client = DeribitIndexPriceClient(
            session=session,
            base_url=str(server.make_url("/api/v2")),
            max_attempts=2,
            retry_backoff_seconds=0,
            max_retry_after_seconds=5,
        )
        price = await client.get_index_price(Ticker.ETH_USD)

    assert price == Decimal("1619.59")
    assert delays[0] == 5.0


def test_parse_retry_after_accepts_http_date(monkeypatch: pytest.MonkeyPatch) -> None:
    fixed_now = datetime(2026, 12, 3, 12, 0, 0, tzinfo=UTC)

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, _tz: object = None) -> datetime:
            return fixed_now

    monkeypatch.setattr("app.infrastructure.deribit.client.datetime", FrozenDatetime)
    future = formatdate(fixed_now.timestamp() + 30, usegmt=True)

    value = _parse_retry_after(future)

    assert value == 30.0


def test_parse_retry_after_accepts_naive_http_date_as_utc(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixed_now = datetime(2026, 12, 3, 12, 0, 0, tzinfo=UTC)

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, _tz: object = None) -> datetime:
            return fixed_now

    monkeypatch.setattr("app.infrastructure.deribit.client.datetime", FrozenDatetime)
    future = time.strftime("%a, %d %b %Y %H:%M:%S", time.gmtime(fixed_now.timestamp() + 30))

    value = _parse_retry_after(future)

    assert value == 30.0


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("3", 3.0),
        ("0", 0.0),
        ("-5", 0.0),
        ("not-a-date", None),
        ("", None),
        (None, None),
        ("nan", None),
        ("inf", None),
    ],
)
def test_parse_retry_after(header: str | None, expected: float | None) -> None:
    assert _parse_retry_after(header) == expected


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
