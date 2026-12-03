"""Versioned API router."""

from fastapi import APIRouter

from app.api.v1.prices import prices_router

api_router = APIRouter()
api_router.include_router(prices_router)
