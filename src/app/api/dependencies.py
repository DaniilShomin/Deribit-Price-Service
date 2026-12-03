"""FastAPI dependencies wiring infrastructure to application services."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.ports import PriceRepository
from app.application.services import PriceQueryService
from app.infrastructure.db.repository import SqlAlchemyPriceRepository


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Yield one database session per request."""
    session_factory = request.app.state.session_factory
    async with session_factory() as session:
        yield session


def get_price_repository(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> PriceRepository:
    return SqlAlchemyPriceRepository(session)


def get_price_query_service(
    repository: Annotated[PriceRepository, Depends(get_price_repository)],
) -> PriceQueryService:
    return PriceQueryService(repository)
