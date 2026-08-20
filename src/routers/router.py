"""Aggregate router: mounts every controller under a single /api prefix."""

from fastapi import APIRouter

from src.controllers import user

api_router = APIRouter(prefix="/api")
api_router.include_router(user.router)
