"""Data access layer: async database operations for the requesttype table."""

from datetime import datetime
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func, insert, select, update
from starlette import status

from src.models.categories.basemodels.for_sqlmodels.request_type import (
    RequestTypeResponse,
)
from src.models.categories.basemodels.response.request_type import (
    RequestTypesResponse,
)
from src.models.categories.sqlmodels.request_type import (
    RequestType,
    RequestTypeCreate,
    RequestTypeUpdate,
)

# Maps the unique index that rejected a write to the i18n key the client shows
_CONFLICT_DETAILS = {
    "ix_requesttype_name": "requesttype-name-already-exists",
}


def _conflict(error: IntegrityError) -> HTTPException:
    """Name the column whose unique index rejected the write."""
    constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
    detail = _CONFLICT_DETAILS.get(constraint, "requesttype-already-exists")
    return HTTPException(status.HTTP_409_CONFLICT, detail)


class RequestTypeCRUD:
    """Every read filters out soft-deleted rows; deletes only stamp deleted_at."""

    @staticmethod
    async def read_request_type(
        request_type_id: str, db: AsyncSession
    ) -> Optional[RequestTypeResponse]:
        result = await db.execute(
            select(RequestType).where(
                RequestType.id == request_type_id, RequestType.deleted_at.is_(None)
            )
        )
        request_type = result.scalars().one_or_none()
        return (
            RequestTypeResponse.model_validate(request_type) if request_type else None
        )

    @staticmethod
    async def read_request_types(
        skip: int, limit: int, db: AsyncSession
    ) -> RequestTypesResponse:
        """Page through request types. An empty page is a 200 with an empty list."""
        alive = RequestType.deleted_at.is_(None)
        total = (
            await db.execute(select(func.count()).select_from(RequestType).where(alive))
        ).scalar()

        # UUIDv7 keys sort by creation time, so the primary key index alone
        # gives a stable, chronological page without touching created_at.
        result = await db.execute(
            select(RequestType)
            .where(alive)
            .order_by(RequestType.id)
            .offset(skip)
            .limit(limit)
        )
        request_types = [
            RequestTypeResponse.model_validate(row) for row in result.scalars()
        ]
        return RequestTypesResponse(total=total, request_types=request_types)

    @staticmethod
    async def create_request_type(
        data: RequestTypeCreate, db: AsyncSession
    ) -> RequestTypeResponse:
        """Let the unique index arbitrate: a pre-check would still race."""
        try:
            result = await db.execute(
                insert(RequestType).values(**data.model_dump()).returning(RequestType)
            )
            request_type = result.scalars().one()
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise _conflict(error) from error
        return RequestTypeResponse.model_validate(request_type)

    @staticmethod
    async def update_request_type(
        request_type_id: str, data: RequestTypeUpdate, db: AsyncSession
    ) -> Optional[RequestTypeResponse]:
        # exclude_unset keeps PATCH semantics: only provided fields are written
        payload = data.model_dump(exclude_unset=True)
        if not payload:
            return await RequestTypeCRUD.read_request_type(request_type_id, db)

        try:
            result = await db.execute(
                update(RequestType)
                .where(
                    RequestType.id == request_type_id,
                    RequestType.deleted_at.is_(None),
                )
                .values(**payload)
                .returning(RequestType)
            )
            request_type = result.scalars().one_or_none()
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise _conflict(error) from error
        return (
            RequestTypeResponse.model_validate(request_type) if request_type else None
        )

    @staticmethod
    async def delete_request_type(request_type_id: str, db: AsyncSession) -> bool:
        """Soft delete. Returns False when the row is missing or already gone."""
        result = await db.execute(
            update(RequestType)
            .where(RequestType.id == request_type_id, RequestType.deleted_at.is_(None))
            .values(deleted_at=datetime.now())
            .returning(RequestType.id)
        )
        deleted = result.scalar() is not None
        await db.commit()
        return deleted
