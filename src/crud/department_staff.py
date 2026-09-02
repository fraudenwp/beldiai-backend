"""Data access layer: async database operations for the department_staff table."""

from datetime import datetime
from typing import List, Optional

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func, insert, select, update
from starlette import status

from src.models.categories.basemodels.for_sqlmodels.department_staff import (
    DepartmentStaffResponse,
)
from src.models.categories.basemodels.response.department_staff import (
    DepartmentStaffsResponse,
)
from src.models.categories.sqlmodels.department_staff import (
    DepartmentStaff,
    DepartmentStaffCreate,
    DepartmentStaffUpdate,
)
from src.utils.password import hash_password

# Maps the unique index that rejected a write to the i18n key the client shows
_CONFLICT_DETAILS = {
    "ix_departmentstaff_email": "staff-email-already-exists",
}


def _conflict(error: IntegrityError) -> HTTPException:
    """Name the column whose unique index rejected the write."""
    constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
    detail = _CONFLICT_DETAILS.get(constraint, "departmentstaff-already-exists")
    return HTTPException(status.HTTP_409_CONFLICT, detail)


class DepartmentStaffCRUD:
    """Every read filters out soft-deleted rows; deletes only stamp deleted_at."""

    @staticmethod
    async def read_department_staff(
        department_staff_id: str, db: AsyncSession
    ) -> Optional[DepartmentStaffResponse]:
        result = await db.execute(
            select(DepartmentStaff).where(
                DepartmentStaff.id == department_staff_id,
                DepartmentStaff.deleted_at.is_(None),
            )
        )
        row = result.scalars().one_or_none()
        return DepartmentStaffResponse.model_validate(row) if row else None

    @staticmethod
    async def read_staff(
        skip: int, limit: int, db: AsyncSession
    ) -> DepartmentStaffsResponse:
        """Page through staff. An empty page is a 200 with an empty list."""
        alive = DepartmentStaff.deleted_at.is_(None)
        total = (
            await db.execute(
                select(func.count()).select_from(DepartmentStaff).where(alive)
            )
        ).scalar()

        # UUIDv7 keys sort by creation time, so the primary key index alone
        # gives a stable, chronological page without touching created_at.
        result = await db.execute(
            select(DepartmentStaff)
            .where(alive)
            .order_by(DepartmentStaff.id)
            .offset(skip)
            .limit(limit)
        )
        rows: List[DepartmentStaffResponse] = [
            DepartmentStaffResponse.model_validate(row) for row in result.scalars()
        ]
        return DepartmentStaffsResponse(total=total, staff=rows)

    @staticmethod
    async def create_department_staff(
        data: DepartmentStaffCreate, db: AsyncSession
    ) -> DepartmentStaffResponse:
        """Let the unique indexes arbitrate: a pre-check would still race."""
        payload = data.model_dump(exclude={"password"})
        payload["password_hash"] = hash_password(data.password)
        try:
            result = await db.execute(
                insert(DepartmentStaff).values(**payload).returning(DepartmentStaff)
            )
            row = result.scalars().one()
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise _conflict(error) from error
        return DepartmentStaffResponse.model_validate(row)

    @staticmethod
    async def update_department_staff(
        department_staff_id: str, data: DepartmentStaffUpdate, db: AsyncSession
    ) -> Optional[DepartmentStaffResponse]:
        # exclude_unset keeps PATCH semantics: only provided fields are written
        payload = data.model_dump(exclude_unset=True)
        if not payload:
            return await DepartmentStaffCRUD.read_department_staff(
                department_staff_id, db
            )

        try:
            result = await db.execute(
                update(DepartmentStaff)
                .where(
                    DepartmentStaff.id == department_staff_id,
                    DepartmentStaff.deleted_at.is_(None),
                )
                .values(**payload)
                .returning(DepartmentStaff)
            )
            row = result.scalars().one_or_none()
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise _conflict(error) from error
        return DepartmentStaffResponse.model_validate(row) if row else None

    @staticmethod
    async def delete_department_staff(
        department_staff_id: str, db: AsyncSession
    ) -> bool:
        """Soft delete. Returns False when the row is missing or already gone."""
        result = await db.execute(
            update(DepartmentStaff)
            .where(
                DepartmentStaff.id == department_staff_id,
                DepartmentStaff.deleted_at.is_(None),
            )
            .values(deleted_at=datetime.now())
            .returning(DepartmentStaff.id)
        )
        deleted = result.scalar() is not None
        await db.commit()
        return deleted
