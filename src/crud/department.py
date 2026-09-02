"""Data access layer: async database operations for the department table."""

from datetime import datetime
from typing import List, Optional

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func, insert, select, update
from starlette import status

from src.models.categories.basemodels.for_sqlmodels.department import DepartmentResponse
from src.models.categories.basemodels.response.department import DepartmentsResponse
from src.models.categories.sqlmodels.department import (
    Department,
    DepartmentCreate,
    DepartmentUpdate,
)

# Maps the unique index that rejected a write to the i18n key the client shows
_CONFLICT_DETAILS = {
    "ix_department_name": "department-name-already-exists",
}


def _conflict(error: IntegrityError) -> HTTPException:
    """Name the column whose unique index rejected the write."""
    constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
    detail = _CONFLICT_DETAILS.get(constraint, "department-already-exists")
    return HTTPException(status.HTTP_409_CONFLICT, detail)


class DepartmentCRUD:
    """Every read filters out soft-deleted rows; deletes only stamp deleted_at."""

    @staticmethod
    async def read_department(
        department_id: str, db: AsyncSession
    ) -> Optional[DepartmentResponse]:
        result = await db.execute(
            select(Department).where(
                Department.id == department_id, Department.deleted_at.is_(None)
            )
        )
        row = result.scalars().one_or_none()
        return DepartmentResponse.model_validate(row) if row else None

    @staticmethod
    async def read_departments(
        skip: int, limit: int, db: AsyncSession
    ) -> DepartmentsResponse:
        """Page through departments. An empty page is a 200 with an empty list."""
        alive = Department.deleted_at.is_(None)
        total = (
            await db.execute(select(func.count()).select_from(Department).where(alive))
        ).scalar()

        # UUIDv7 keys sort by creation time, so the primary key index alone
        # gives a stable, chronological page without touching created_at.
        result = await db.execute(
            select(Department)
            .where(alive)
            .order_by(Department.id)
            .offset(skip)
            .limit(limit)
        )
        rows: List[DepartmentResponse] = [
            DepartmentResponse.model_validate(row) for row in result.scalars()
        ]
        return DepartmentsResponse(total=total, departments=rows)

    @staticmethod
    async def create_department(
        data: DepartmentCreate, db: AsyncSession
    ) -> DepartmentResponse:
        """Let the unique indexes arbitrate: a pre-check would still race."""
        payload = data.model_dump()
        try:
            result = await db.execute(
                insert(Department).values(**payload).returning(Department)
            )
            row = result.scalars().one()
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise _conflict(error) from error
        return DepartmentResponse.model_validate(row)

    @staticmethod
    async def update_department(
        department_id: str, data: DepartmentUpdate, db: AsyncSession
    ) -> Optional[DepartmentResponse]:
        # exclude_unset keeps PATCH semantics: only provided fields are written
        payload = data.model_dump(exclude_unset=True)
        if not payload:
            return await DepartmentCRUD.read_department(department_id, db)

        try:
            result = await db.execute(
                update(Department)
                .where(Department.id == department_id, Department.deleted_at.is_(None))
                .values(**payload)
                .returning(Department)
            )
            row = result.scalars().one_or_none()
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise _conflict(error) from error
        return DepartmentResponse.model_validate(row) if row else None

    @staticmethod
    async def delete_department(department_id: str, db: AsyncSession) -> bool:
        """Soft delete. Returns False when the row is missing or already gone."""
        result = await db.execute(
            update(Department)
            .where(Department.id == department_id, Department.deleted_at.is_(None))
            .values(deleted_at=datetime.now())
            .returning(Department.id)
        )
        deleted = result.scalar() is not None
        await db.commit()
        return deleted
