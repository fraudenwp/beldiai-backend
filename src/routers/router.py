"""Aggregate router: mounts every controller onto the application."""

from fastapi import APIRouter

from src.controllers import user

api_router = APIRouter()
api_router.include_router(user.router)
