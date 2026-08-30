"""Data access layer: async database operations for the requestcategory table."""

from datetime import datetime
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func, insert, select, update
from starlette import status

from src.models.categories.basemodels.for_sqlmodels.request_category import (
    RequestCategoryResponse,
)
from src.models.categories.basemodels.response.request_category import (
    RequestCategoriesResponse,
)
from src.models.categories.sqlmodels.request_category import (
    RequestCategory,
    RequestCategoryCreate,
    RequestCategoryUpdate,
)

# Maps the unique index that rejected a write to the i18n key the client shows
_CONFLICT_DETAILS = {
    "ix_requestcategory_name": "requestcategory-name-already-exists",
}


def _conflict(error: IntegrityError) -> HTTPException:
    """Name the column whose unique index rejected the write."""
    constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
    detail = _CONFLICT_DETAILS.get(constraint, "requestcategory-already-exists")
    return HTTPException(status.HTTP_409_CONFLICT, detail)


class RequestCategoryCRUD:
    """Every read filters out soft-deleted rows; deletes only stamp deleted_at."""

    @staticmethod
    async def read_request_category(
        request_category_id: str, db: AsyncSession
    ) -> Optional[RequestCategoryResponse]:
        result = await db.execute(
            select(RequestCategory).where(
                RequestCategory.id == request_category_id,
                RequestCategory.deleted_at.is_(None),
            )
        )
        request_category = result.scalars().one_or_none()
        return (
            RequestCategoryResponse.model_validate(request_category)
            if request_category
            else None
        )

    @staticmethod
    async def read_request_categories(
        skip: int, limit: int, db: AsyncSession
    ) -> RequestCategoriesResponse:
        """Page through request categories. An empty page is a 200 with an
        empty list.
        """
        alive = RequestCategory.deleted_at.is_(None)
        total = (
            await db.execute(
                select(func.count()).select_from(RequestCategory).where(alive)
            )
        ).scalar()

        # UUIDv7 keys sort by creation time, so the primary key index alone
        # gives a stable, chronological page without touching created_at.
        result = await db.execute(
            select(RequestCategory)
            .where(alive)
            .order_by(RequestCategory.id)
            .offset(skip)
            .limit(limit)
        )
        request_categories = [
            RequestCategoryResponse.model_validate(row) for row in result.scalars()
        ]
        return RequestCategoriesResponse(
            total=total, request_categories=request_categories
        )

    @staticmethod
    async def create_request_category(
        data: RequestCategoryCreate, db: AsyncSession
    ) -> RequestCategoryResponse:
        """Let the unique index arbitrate: a pre-check would still race."""
        try:
            result = await db.execute(
                insert(RequestCategory)
                .values(**data.model_dump())
                .returning(RequestCategory)
            )
            request_category = result.scalars().one()
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise _conflict(error) from error
        return RequestCategoryResponse.model_validate(request_category)

    @staticmethod
    async def update_request_category(
        request_category_id: str, data: RequestCategoryUpdate, db: AsyncSession
    ) -> Optional[RequestCategoryResponse]:
        # exclude_unset keeps PATCH semantics: only provided fields are written
        payload = data.model_dump(exclude_unset=True)
        if not payload:
            return await RequestCategoryCRUD.read_request_category(
                request_category_id, db
            )

        try:
            result = await db.execute(
                update(RequestCategory)
                .where(
                    RequestCategory.id == request_category_id,
                    RequestCategory.deleted_at.is_(None),
                )
                .values(**payload)
                .returning(RequestCategory)
            )
            request_category = result.scalars().one_or_none()
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise _conflict(error) from error
        return (
            RequestCategoryResponse.model_validate(request_category)
            if request_category
            else None
        )

    @staticmethod
    async def delete_request_category(
        request_category_id: str, db: AsyncSession
    ) -> bool:
        """Soft delete. Returns False when the row is missing or already gone."""
        result = await db.execute(
            update(RequestCategory)
            .where(
                RequestCategory.id == request_category_id,
                RequestCategory.deleted_at.is_(None),
            )
            .values(deleted_at=datetime.now())
            .returning(RequestCategory.id)
        )
        deleted = result.scalar() is not None
        await db.commit()
        return deleted
