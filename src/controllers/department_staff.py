"""DepartmentStaff endpoints. Kept thin: each route delegates straight to the crud
layer.
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from src.constants.role import Role
from src.crud.department_staff import DepartmentStaffCRUD
from src.database import get_session
from src.models.categories.basemodels.for_sqlmodels.department_staff import (
    DepartmentStaffResponse,
)
from src.models.categories.basemodels.response.base import MessageResponse
from src.models.categories.basemodels.response.department_staff import (
    DepartmentStaffsResponse,
)
from src.models.categories.sqlmodels.department_staff import (
    DepartmentStaffCreate,
    DepartmentStaffUpdate,
)
from src.utils.current_user import CurrentUser, require_role

router = APIRouter(prefix="/department_staff", tags=["department_staff"])


class DepartmentStaffController:
    """HTTP concerns only: status codes, 404s, query-parameter validation."""

    @staticmethod
    @router.get(
        "/",
        response_model=DepartmentStaffsResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_staff(
        skip: int = Query(0, ge=0),
        limit: int = Query(100, ge=1, le=1000),
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        return await DepartmentStaffCRUD.read_staff(skip, limit, db)

    @staticmethod
    @router.get(
        "/{department_staff_id}",
        response_model=DepartmentStaffResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_department_staff(
        department_staff_id: str,
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        row = await DepartmentStaffCRUD.read_department_staff(department_staff_id, db)
        if row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "departmentstaff-not-found")
        return row

    @staticmethod
    @router.post(
        "/",
        response_model=DepartmentStaffResponse,
        status_code=status.HTTP_200_OK,
    )
    async def create_department_staff(
        data: DepartmentStaffCreate,
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        return await DepartmentStaffCRUD.create_department_staff(data, db)

    @staticmethod
    @router.patch(
        "/{department_staff_id}",
        response_model=DepartmentStaffResponse,
        status_code=status.HTTP_200_OK,
    )
    async def update_department_staff(
        department_staff_id: str,
        data: DepartmentStaffUpdate,
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        row = await DepartmentStaffCRUD.update_department_staff(
            department_staff_id, data, db
        )
        if row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "departmentstaff-not-found")
        return row

    @staticmethod
    @router.delete(
        "/{department_staff_id}",
        response_model=MessageResponse,
        status_code=status.HTTP_200_OK,
    )
    async def delete_department_staff(
        department_staff_id: str,
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        if not await DepartmentStaffCRUD.delete_department_staff(
            department_staff_id, db
        ):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "departmentstaff-not-found")
        return MessageResponse(message="departmentstaff-deleted")
