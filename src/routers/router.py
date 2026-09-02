"""Aggregate router: mounts every controller onto the application."""

from fastapi import APIRouter

from src.controllers import auth, request, request_category, request_type, user

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(request.router)
api_router.include_router(request_category.router)
api_router.include_router(request_type.router)
api_router.include_router(user.router)
