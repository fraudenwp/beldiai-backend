"""Data access layer: async database operations for the administrator table."""

from datetime import datetime
from typing import List, Optional

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func, insert, select, update
from starlette import status

from src.models.categories.basemodels.for_sqlmodels.administrator import (
    AdministratorResponse,
)
from src.models.categories.basemodels.response.administrator import (
    AdministratorsResponse,
)
from src.models.categories.sqlmodels.administrator import (
    Administrator,
    AdministratorCreate,
    AdministratorUpdate,
)
from src.utils.password import hash_password

# Maps the unique index that rejected a write to the i18n key the client shows
_CONFLICT_DETAILS = {
    "ix_administrator_email": "administrator-email-already-exists",
}


def _conflict(error: IntegrityError) -> HTTPException:
    """Name the column whose unique index rejected the write."""
    constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
    detail = _CONFLICT_DETAILS.get(constraint, "administrator-already-exists")
    return HTTPException(status.HTTP_409_CONFLICT, detail)


class AdministratorCRUD:
    """Every read filters out soft-deleted rows; deletes only stamp deleted_at."""

    @staticmethod
    async def read_administrator(
        administrator_id: str, db: AsyncSession
    ) -> Optional[AdministratorResponse]:
        result = await db.execute(
            select(Administrator).where(
                Administrator.id == administrator_id, Administrator.deleted_at.is_(None)
            )
        )
        row = result.scalars().one_or_none()
        return AdministratorResponse.model_validate(row) if row else None

    @staticmethod
    async def read_administrators(
        skip: int, limit: int, db: AsyncSession
    ) -> AdministratorsResponse:
        """Page through administrators. An empty page is a 200 with an empty list."""
        alive = Administrator.deleted_at.is_(None)
        total = (
            await db.execute(
                select(func.count()).select_from(Administrator).where(alive)
            )
        ).scalar()

        # UUIDv7 keys sort by creation time, so the primary key index alone
        # gives a stable, chronological page without touching created_at.
        result = await db.execute(
            select(Administrator)
            .where(alive)
            .order_by(Administrator.id)
            .offset(skip)
            .limit(limit)
        )
        rows: List[AdministratorResponse] = [
            AdministratorResponse.model_validate(row) for row in result.scalars()
        ]
        return AdministratorsResponse(total=total, administrators=rows)

    @staticmethod
    async def create_administrator(
        data: AdministratorCreate, db: AsyncSession
    ) -> AdministratorResponse:
        """Let the unique indexes arbitrate: a pre-check would still race."""
        payload = data.model_dump(exclude={"password"})
        payload["password_hash"] = hash_password(data.password)
        try:
            result = await db.execute(
                insert(Administrator).values(**payload).returning(Administrator)
            )
            row = result.scalars().one()
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise _conflict(error) from error
        return AdministratorResponse.model_validate(row)

    @staticmethod
    async def update_administrator(
        administrator_id: str, data: AdministratorUpdate, db: AsyncSession
    ) -> Optional[AdministratorResponse]:
        # exclude_unset keeps PATCH semantics: only provided fields are written
        payload = data.model_dump(exclude_unset=True)
        if not payload:
            return await AdministratorCRUD.read_administrator(administrator_id, db)

        try:
            result = await db.execute(
                update(Administrator)
                .where(
                    Administrator.id == administrator_id,
                    Administrator.deleted_at.is_(None),
                )
                .values(**payload)
                .returning(Administrator)
            )
            row = result.scalars().one_or_none()
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise _conflict(error) from error
        return AdministratorResponse.model_validate(row) if row else None

    @staticmethod
    async def delete_administrator(administrator_id: str, db: AsyncSession) -> bool:
        """Soft delete. Returns False when the row is missing or already gone."""
        result = await db.execute(
            update(Administrator)
            .where(
                Administrator.id == administrator_id, Administrator.deleted_at.is_(None)
            )
            .values(deleted_at=datetime.now())
            .returning(Administrator.id)
        )
        deleted = result.scalar() is not None
        await db.commit()
        return deleted
