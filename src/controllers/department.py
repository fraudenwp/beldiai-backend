"""Department endpoints. Kept thin: each route delegates straight to the crud
layer.
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from src.constants.role import Role
from src.crud.department import DepartmentCRUD
from src.database import get_session
from src.models.categories.basemodels.for_sqlmodels.department import DepartmentResponse
from src.models.categories.basemodels.response.base import MessageResponse
from src.models.categories.basemodels.response.department import DepartmentsResponse
from src.models.categories.sqlmodels.department import (
    DepartmentCreate,
    DepartmentUpdate,
)
from src.utils.current_user import CurrentUser, require_role

router = APIRouter(prefix="/department", tags=["department"])


class DepartmentController:
    """HTTP concerns only: status codes, 404s, query-parameter validation."""

    @staticmethod
    @router.get(
        "/",
        response_model=DepartmentsResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_departments(
        skip: int = Query(0, ge=0),
        limit: int = Query(100, ge=1, le=1000),
        db: AsyncSession = Depends(get_session),
    ):
        return await DepartmentCRUD.read_departments(skip, limit, db)

    @staticmethod
    @router.get(
        "/{department_id}",
        response_model=DepartmentResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_department(
        department_id: str,
        db: AsyncSession = Depends(get_session),
    ):
        row = await DepartmentCRUD.read_department(department_id, db)
        if row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "department-not-found")
        return row

    @staticmethod
    @router.post(
        "/",
        response_model=DepartmentResponse,
        status_code=status.HTTP_200_OK,
    )
    async def create_department(
        data: DepartmentCreate,
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        return await DepartmentCRUD.create_department(data, db)

    @staticmethod
    @router.patch(
        "/{department_id}",
        response_model=DepartmentResponse,
        status_code=status.HTTP_200_OK,
    )
    async def update_department(
        department_id: str,
        data: DepartmentUpdate,
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        row = await DepartmentCRUD.update_department(department_id, data, db)
        if row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "department-not-found")
        return row

    @staticmethod
    @router.delete(
        "/{department_id}",
        response_model=MessageResponse,
        status_code=status.HTTP_200_OK,
    )
    async def delete_department(
        department_id: str,
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        if not await DepartmentCRUD.delete_department(department_id, db):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "department-not-found")
        return MessageResponse(message="department-deleted")
