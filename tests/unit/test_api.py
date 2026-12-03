"""API contract tests with an in-memory repository."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.api.dependencies import get_price_repository, get_session
from app.core.config import Settings
from app.domain.entities import PriceTick
from app.domain.tickers import Ticker
from app.main import create_app
from tests.support import InMemoryPriceRepository


def _settings(tmp_path: Path, **overrides: object) -> Settings:
    return Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://test:test@localhost:5432/test",
        celery_data_dir=tmp_path / "celery",
        log_level="WARNING",
        environment="test",
        **overrides,
    )


class _SessionStub:
    def __init__(self, error: Exception | None = None) -> None:
        self._error = error

    async def execute(self, statement: object) -> None:
        if self._error is not None:
            raise self._error


class _BoomRepository(InMemoryPriceRepository):
    async def get_latest(self, ticker: Ticker) -> PriceTick | None:
        raise RuntimeError("boom")


@asynccontextmanager
async def _client(
    repository: InMemoryPriceRepository,
    tmp_path: Path,
    *,
    session: object | None = None,
    settings: Settings | None = None,
) -> AsyncIterator[httpx.AsyncClient]:
    application = create_app(settings or _settings(tmp_path))
    application.dependency_overrides[get_price_repository] = lambda: repository
    if session is not None:
        # /health depends on get_session, not on the repository.
        application.dependency_overrides[get_session] = lambda: session
    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


def _repository() -> InMemoryPriceRepository:
    return InMemoryPriceRepository(
        [
            PriceTick(ticker=Ticker.BTC_USD, price=Decimal("100.5"), timestamp=1_000),
            PriceTick(ticker=Ticker.BTC_USD, price=Decimal("200.5"), timestamp=2_000),
            PriceTick(ticker=Ticker.ETH_USD, price=Decimal("10.5"), timestamp=1_500),
        ]
    )


async def test_list_prices_requires_ticker(tmp_path: Path) -> None:
    async with _client(_repository(), tmp_path) as client:
        response = await client.get("/api/v1/prices")

    assert response.status_code == 422


async def test_list_prices_returns_ticker_data_newest_first(tmp_path: Path) -> None:
    async with _client(_repository(), tmp_path) as client:
        response = await client.get("/api/v1/prices", params={"ticker": "btc_usd"})

    assert response.status_code == 200
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.json() == {
        "items": [
            {"ticker": "btc_usd", "price": 200.5, "timestamp": 2_000},
            {"ticker": "btc_usd", "price": 100.5, "timestamp": 1_000},
        ],
        "total": 2,
        "limit": 100,
        "offset": 0,
    }


async def test_list_prices_supports_pagination(tmp_path: Path) -> None:
    async with _client(_repository(), tmp_path) as client:
        response = await client.get(
            "/api/v1/prices",
            params={"ticker": "btc_usd", "limit": 1, "offset": 1},
        )

    payload = response.json()
    assert response.status_code == 200
    assert payload["items"] == [{"ticker": "btc_usd", "price": 100.5, "timestamp": 1_000}]
    assert payload["total"] == 2
    assert payload["limit"] == 1
    assert payload["offset"] == 1


async def test_latest_price_returns_newest_tick(tmp_path: Path) -> None:
    async with _client(_repository(), tmp_path) as client:
        response = await client.get("/api/v1/prices/latest", params={"ticker": "btc_usd"})

    assert response.status_code == 200
    assert response.json() == {"ticker": "btc_usd", "price": 200.5, "timestamp": 2_000}


async def test_latest_price_requires_ticker(tmp_path: Path) -> None:
    async with _client(_repository(), tmp_path) as client:
        response = await client.get("/api/v1/prices/latest")

    assert response.status_code == 422


async def test_latest_price_returns_404_when_no_data(tmp_path: Path) -> None:
    async with _client(InMemoryPriceRepository(), tmp_path) as client:
        response = await client.get("/api/v1/prices/latest", params={"ticker": "eth_usd"})

    assert response.status_code == 404
    assert response.json()["detail"] == "No prices found for ticker 'eth_usd'"


async def test_by_date_filters_inclusive_range(tmp_path: Path) -> None:
    async with _client(_repository(), tmp_path) as client:
        response = await client.get(
            "/api/v1/prices/by-date",
            params={"ticker": "btc_usd", "from": 1_500, "to": 2_000},
        )

    payload = response.json()
    assert response.status_code == 200
    assert [item["timestamp"] for item in payload["items"]] == [2_000]
    assert payload["total"] == 1


async def test_by_date_requires_at_least_one_bound(tmp_path: Path) -> None:
    async with _client(_repository(), tmp_path) as client:
        response = await client.get(
            "/api/v1/prices/by-date",
            params={"ticker": "btc_usd"},
        )

    assert response.status_code == 422


async def test_by_date_rejects_inverted_range(tmp_path: Path) -> None:
    async with _client(_repository(), tmp_path) as client:
        response = await client.get(
            "/api/v1/prices/by-date",
            params={"ticker": "btc_usd", "from": 2_000, "to": 1_000},
        )

    assert response.status_code == 422


async def test_unknown_ticker_is_rejected(tmp_path: Path) -> None:
    async with _client(_repository(), tmp_path) as client:
        response = await client.get("/api/v1/prices", params={"ticker": "sol_usd"})

    assert response.status_code == 422


@pytest.mark.parametrize("limit", [0, 1001])
async def test_limit_is_validated(tmp_path: Path, limit: int) -> None:
    async with _client(_repository(), tmp_path) as client:
        response = await client.get(
            "/api/v1/prices",
            params={"ticker": "btc_usd", "limit": limit},
        )

    assert response.status_code == 422


async def test_by_date_supports_only_upper_bound(tmp_path: Path) -> None:
    async with _client(_repository(), tmp_path) as client:
        response = await client.get(
            "/api/v1/prices/by-date",
            params={"ticker": "btc_usd", "to": 1_500},
        )

    payload = response.json()
    assert response.status_code == 200
    assert [item["timestamp"] for item in payload["items"]] == [1_000]


async def test_by_date_requires_ticker(tmp_path: Path) -> None:
    async with _client(_repository(), tmp_path) as client:
        response = await client.get(
            "/api/v1/prices/by-date",
            params={"from": 1_000},
        )

    assert response.status_code == 422


async def test_by_date_rejects_timestamp_above_signed_bigint(tmp_path: Path) -> None:
    async with _client(_repository(), tmp_path) as client:
        response = await client.get(
            "/api/v1/prices/by-date",
            params={"ticker": "btc_usd", "from": 2**63},
        )

    assert response.status_code == 422


async def test_offset_rejects_value_above_signed_bigint(tmp_path: Path) -> None:
    async with _client(_repository(), tmp_path) as client:
        response = await client.get(
            "/api/v1/prices",
            params={"ticker": "btc_usd", "offset": 2**63},
        )

    assert response.status_code == 422


async def test_health_returns_ok_when_database_is_available(tmp_path: Path) -> None:
    async with _client(
        _repository(),
        tmp_path,
        session=_SessionStub(),
    ) as client:
        response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_health_returns_503_when_sqlalchemy_fails(tmp_path: Path) -> None:
    async with _client(
        _repository(),
        tmp_path,
        session=_SessionStub(SQLAlchemyError("database is down")),
    ) as client:
        response = await client.get("/health")

    assert response.status_code == 503
    assert response.json()["detail"] == "Database is unavailable"


async def test_request_id_is_echoed_back(tmp_path: Path) -> None:
    async with _client(_repository(), tmp_path) as client:
        response = await client.get(
            "/api/v1/prices",
            params={"ticker": "btc_usd"},
            headers={"X-Request-ID": "req-123"},
        )

    assert response.headers["X-Request-ID"] == "req-123"


async def test_request_id_is_generated_when_missing(tmp_path: Path) -> None:
    async with _client(_repository(), tmp_path) as client:
        response = await client.get("/api/v1/prices", params={"ticker": "btc_usd"})

    request_id = response.headers["X-Request-ID"]
    assert len(request_id) == 32
    int(request_id, 16)


async def test_unsafe_request_id_is_replaced(tmp_path: Path) -> None:
    async with _client(_repository(), tmp_path) as client:
        response = await client.get(
            "/api/v1/prices",
            params={"ticker": "btc_usd"},
            headers={"X-Request-ID": "bad id with spaces"},
        )

    assert response.headers["X-Request-ID"] != "bad id with spaces"
    assert len(response.headers["X-Request-ID"]) == 32


async def test_unhandled_error_returns_request_id(tmp_path: Path) -> None:
    async with _client(_BoomRepository(), tmp_path) as client:
        response = await client.get(
            "/api/v1/prices/latest",
            params={"ticker": "btc_usd"},
            headers={"X-Request-ID": "boom-1"},
        )

    assert response.status_code == 500
    assert response.headers["X-Request-ID"] == "boom-1"
    assert response.json() == {"detail": "Internal server error"}


async def test_rate_limit_returns_429(tmp_path: Path) -> None:
    settings = _settings(
        tmp_path,
        api_rate_limit_requests=2,
        api_rate_limit_window_seconds=60,
    )
    async with _client(_repository(), tmp_path, settings=settings) as client:
        first = await client.get("/api/v1/prices", params={"ticker": "btc_usd"})
        second = await client.get("/api/v1/prices", params={"ticker": "btc_usd"})
        limited = await client.get(
            "/api/v1/prices",
            params={"ticker": "btc_usd"},
            headers={"X-Request-ID": "limited-1"},
        )

    assert first.status_code == 200
    assert first.headers["X-RateLimit-Limit"] == "2"
    assert first.headers["X-RateLimit-Remaining"] == "1"
    assert second.status_code == 200
    assert second.headers["X-RateLimit-Remaining"] == "0"
    assert limited.status_code == 429
    assert limited.headers["X-RateLimit-Limit"] == "2"
    assert limited.headers["X-RateLimit-Remaining"] == "0"
    assert limited.headers["Retry-After"] == "30"
    assert limited.headers["X-Request-ID"] == "limited-1"
    assert limited.json() == {"detail": "Too many requests"}


async def test_health_is_rate_limited(tmp_path: Path) -> None:
    settings = _settings(
        tmp_path,
        api_rate_limit_requests=1,
        api_rate_limit_window_seconds=60,
    )
    async with _client(
        _repository(),
        tmp_path,
        session=_SessionStub(),
        settings=settings,
    ) as client:
        first = await client.get("/health")
        limited = await client.get("/health")

    assert first.status_code == 200
    assert limited.status_code == 429
    assert limited.headers["X-RateLimit-Limit"] == "1"


async def test_documentation_paths_are_exempt_from_rate_limit(tmp_path: Path) -> None:
    settings = _settings(
        tmp_path,
        api_rate_limit_requests=1,
        api_rate_limit_window_seconds=60,
    )
    async with _client(_repository(), tmp_path, settings=settings) as client:
        assert (await client.get("/api/v1/prices", params={"ticker": "btc_usd"})).status_code == 200
        for path in ("/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"):
            assert (await client.get(path)).status_code == 200
        limited = await client.get("/api/v1/prices", params={"ticker": "btc_usd"})

    assert limited.status_code == 429


async def test_rate_limit_can_be_disabled(tmp_path: Path) -> None:
    settings = _settings(
        tmp_path,
        api_rate_limit_enabled=False,
        api_rate_limit_requests=1,
    )
    async with _client(_repository(), tmp_path, settings=settings) as client:
        responses = [
            await client.get("/api/v1/prices", params={"ticker": "btc_usd"}) for _ in range(3)
        ]

    assert all(response.status_code == 200 for response in responses)
    assert all("X-RateLimit-Limit" not in response.headers for response in responses)


async def test_health_returns_503_on_socket_error(tmp_path: Path) -> None:
    async with _client(
        _repository(),
        tmp_path,
        session=_SessionStub(OSError("dns failure")),
    ) as client:
        response = await client.get("/health")

    assert response.status_code == 503
