"""Administrator endpoints. Kept thin: each route delegates straight to the crud
layer.
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from src.constants.role import Role
from src.crud.administrator import AdministratorCRUD
from src.database import get_session
from src.models.categories.basemodels.for_sqlmodels.administrator import (
    AdministratorResponse,
)
from src.models.categories.basemodels.response.administrator import (
    AdministratorsResponse,
)
from src.models.categories.basemodels.response.base import MessageResponse
from src.models.categories.sqlmodels.administrator import (
    AdministratorCreate,
    AdministratorUpdate,
)
from src.utils.current_user import CurrentUser, require_role

router = APIRouter(prefix="/administrator", tags=["administrator"])


class AdministratorController:
    """HTTP concerns only: status codes, 404s, query-parameter validation."""

    @staticmethod
    @router.get(
        "/",
        response_model=AdministratorsResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_administrators(
        skip: int = Query(0, ge=0),
        limit: int = Query(100, ge=1, le=1000),
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        return await AdministratorCRUD.read_administrators(skip, limit, db)

    @staticmethod
    @router.get(
        "/{administrator_id}",
        response_model=AdministratorResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_administrator(
        administrator_id: str,
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        row = await AdministratorCRUD.read_administrator(administrator_id, db)
        if row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "administrator-not-found")
        return row

    @staticmethod
    @router.post(
        "/",
        response_model=AdministratorResponse,
        status_code=status.HTTP_200_OK,
    )
    async def create_administrator(
        data: AdministratorCreate,
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        return await AdministratorCRUD.create_administrator(data, db)

    @staticmethod
    @router.patch(
        "/{administrator_id}",
        response_model=AdministratorResponse,
        status_code=status.HTTP_200_OK,
    )
    async def update_administrator(
        administrator_id: str,
        data: AdministratorUpdate,
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        row = await AdministratorCRUD.update_administrator(administrator_id, data, db)
        if row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "administrator-not-found")
        return row

    @staticmethod
    @router.delete(
        "/{administrator_id}",
        response_model=MessageResponse,
        status_code=status.HTTP_200_OK,
    )
    async def delete_administrator(
        administrator_id: str,
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        if not await AdministratorCRUD.delete_administrator(administrator_id, db):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "administrator-not-found")
        return MessageResponse(message="administrator-deleted")
