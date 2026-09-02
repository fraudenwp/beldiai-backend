"""User endpoints. Kept thin: each route delegates straight to the crud layer."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from src.constants.role import Role
from src.crud.user import UserCRUD
from src.database import get_session
from src.models.categories.basemodels.for_sqlmodels.user import UserResponse
from src.models.categories.basemodels.response.base import MessageResponse
from src.models.categories.basemodels.response.user import UsersResponse
from src.models.categories.sqlmodels.user import UserCreate, UserUpdate
from src.utils.current_user import (
    CurrentUser,
    require_role,
    require_self_or_administrator,
)

router = APIRouter(prefix="/user", tags=["user"])


class UserController:
    """HTTP concerns only: status codes, 404s, query-parameter validation."""

    @staticmethod
    @router.get(
        "/",
        response_model=UsersResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_users(
        skip: int = Query(0, ge=0),
        limit: int = Query(100, ge=1, le=1000),
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        """Administrator only: this is the citizen roster, names and e-mails."""
        return await UserCRUD.read_users(skip, limit, db)

    @staticmethod
    @router.get(
        "/{user_id}",
        response_model=UserResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_user(
        user_id: str,
        _: CurrentUser = Depends(require_self_or_administrator("user_id")),
        db: AsyncSession = Depends(get_session),
    ):
        user = await UserCRUD.read_user(user_id, db)
        if user is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "user-not-found")
        return user

    @staticmethod
    @router.post(
        "/",
        response_model=UserResponse,
        status_code=status.HTTP_200_OK,
    )
    async def create_user(
        data: UserCreate,
        db: AsyncSession = Depends(get_session),
    ):
        """Open on purpose: this is how a citizen self-registers."""
        return await UserCRUD.create_user(data, db)

    @staticmethod
    @router.patch(
        "/{user_id}",
        response_model=UserResponse,
        status_code=status.HTTP_200_OK,
    )
    async def update_user(
        user_id: str,
        data: UserUpdate,
        _: CurrentUser = Depends(require_self_or_administrator("user_id")),
        db: AsyncSession = Depends(get_session),
    ):
        user = await UserCRUD.update_user(user_id, data, db)
        if user is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "user-not-found")
        return user

    @staticmethod
    @router.delete(
        "/{user_id}",
        response_model=MessageResponse,
        status_code=status.HTTP_200_OK,
    )
    async def delete_user(
        user_id: str,
        _: CurrentUser = Depends(require_self_or_administrator("user_id")),
        db: AsyncSession = Depends(get_session),
    ):
        if not await UserCRUD.delete_user(user_id, db):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "user-not-found")
        return MessageResponse(message="user-deleted")
