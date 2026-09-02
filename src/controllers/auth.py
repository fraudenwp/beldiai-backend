"""Auth endpoints. Kept thin: each route delegates straight to the crud layer."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, EmailStr
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from src.crud.auth import AuthCRUD
from src.database import get_session
from src.models.categories.basemodels.response.auth import TokenResponse
from src.models.categories.basemodels.response.base import MessageResponse

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


class LogoutRequest(BaseModel):
    refresh_token: str


class AuthController:
    """HTTP concerns only: request-body validation, status codes."""

    @staticmethod
    @router.post(
        "/login",
        response_model=TokenResponse,
        status_code=status.HTTP_200_OK,
    )
    async def login(
        data: LoginRequest,
        db: AsyncSession = Depends(get_session),
    ):
        return await AuthCRUD.login(data.email, data.password, db)

    @staticmethod
    @router.post(
        "/refresh",
        response_model=TokenResponse,
        status_code=status.HTTP_200_OK,
    )
    async def refresh(
        data: RefreshRequest,
        db: AsyncSession = Depends(get_session),
    ):
        return await AuthCRUD.refresh(data.refresh_token, db)

    @staticmethod
    @router.post(
        "/logout",
        response_model=MessageResponse,
        status_code=status.HTTP_200_OK,
    )
    async def logout(data: LogoutRequest):
        await AuthCRUD.logout(data.refresh_token)
        return MessageResponse(message="logged-out")
