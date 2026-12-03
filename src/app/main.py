"""FastAPI application factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from app.api.health import health_router
from app.api.middleware import add_request_logging
from app.api.v1.router import api_router
from app.application.errors import InvalidPeriodError
from app.core.config import Settings
from app.core.logging import configure_logging
from app.infrastructure.db.session import create_database_engine, create_session_factory


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the ASGI application.

    The factory keeps configuration and infrastructure out of module-level
    state, which makes the app easy to test with overridden dependencies.
    """
    resolved_settings = settings or Settings()
    configure_logging(resolved_settings.log_level, resolved_settings.log_format)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        engine = create_database_engine(resolved_settings)
        application.state.engine = engine
        application.state.session_factory = create_session_factory(engine)
        try:
            yield
        finally:
            await engine.dispose()

    application = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        description=(
            "Stores Deribit BTC/ETH index prices every minute and exposes them "
            "through read-only endpoints."
        ),
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )
    application.include_router(api_router, prefix="/api/v1")
    application.include_router(health_router)
    add_request_logging(application, resolved_settings)

    @application.exception_handler(InvalidPeriodError)
    async def handle_invalid_period(
        request: Request,
        exc: InvalidPeriodError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={"detail": str(exc)},
        )

    @application.get("/", include_in_schema=False)
    async def root() -> dict[str, str]:
        return {
            "service": resolved_settings.app_name,
            "docs": "/docs",
            "health": "/health",
        }

    return application
