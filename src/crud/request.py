"""Data access layer: async database operations for the request table."""

from datetime import datetime
from typing import List, Optional

from fastapi import HTTPException
from pydantic import TypeAdapter
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func, insert, select, update
from starlette import status

from src.constants.resolution_status import ResolutionStatus
from src.constants.review_status import ReviewStatus
from src.models.categories.basemodels.for_sqlmodels.request import RequestResponse
from src.models.categories.basemodels.response.request import RequestsResponse
from src.models.categories.sqlmodels.request import (
    Request,
    RequestCreate,
    RequestUpdate,
)
from src.models.categories.sqlmodels.request_resolution_status_history import (
    RequestResolutionStatusHistory,
)
from src.models.categories.sqlmodels.request_review_status_history import (
    RequestReviewStatusHistory,
)
from src.utils.tracking_code import generate_tracking_code

_REQUEST_LIST_ADAPTER = TypeAdapter(List[RequestResponse])

_TRACKING_CODE_CONSTRAINT = "ix_request_tracking_code"
_MAX_TRACKING_CODE_ATTEMPTS = 5

_FOREIGN_KEY_DETAILS = {
    "request_user_id_fkey": "user-not-found",
    "request_request_type_id_fkey": "request-type-not-found",
    "request_request_category_id_fkey": "request-category-not-found",
    "request_department_id_fkey": "department-not-found",
}


def _constraint_name(error: IntegrityError) -> Optional[str]:
    return getattr(getattr(error.orig, "diag", None), "constraint_name", None)


class RequestCRUD:
    """Every read filters out soft-deleted rows; delete only stamp deleted_at."""

    @staticmethod
    async def create_request(data: RequestCreate, db: AsyncSession) -> RequestResponse:
        """Create a request filed by a signed-in citizen or guest.

        A guest (no user_id) must leave a way to be reached: at least one of
        guest_name/guest_email. tracking_code is generated here, never taken
        from the client; a collision is regenerated rather than surfaced -
        see the retry loop below.
        """

        if data.user_id is None and not data.guest_name and not data.guest_email:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "guest-contact-required"
            )

        payload = data.model_dump()
        for _ in range(_MAX_TRACKING_CODE_ATTEMPTS):
            payload["tracking_code"] = generate_tracking_code()
            stmt = insert(Request).values(**payload).returning(Request)
            try:
                result = await db.execute(stmt)
                request = result.scalars().one()
                await db.commit()
                return RequestResponse.model_validate(request)
            except IntegrityError as error:
                await db.rollback()
                constraint = _constraint_name(error)
                if constraint != _TRACKING_CODE_CONSTRAINT:
                    detail = _FOREIGN_KEY_DETAILS.get(constraint, "request-invalid")
                    raise HTTPException(
                        status.HTTP_422_UNPROCESSABLE_ENTITY, detail
                    ) from error
                # else: tracking_code collided, loop around and try a new one

        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, "tracking-code-generation-failed"
        )

    @staticmethod
    async def read_request(
        request_id: str, db: AsyncSession
    ) -> Optional[RequestResponse]:
        stmt = select(Request).where(
            Request.id == request_id, Request.deleted_at.is_(None)
        )
        result = await db.execute(stmt)
        request = result.scalars().one_or_none()
        return RequestResponse.model_validate(request) if request is not None else None

    @staticmethod
    async def read_request_by_tracking_code(
        tracking_code: str, db: AsyncSession
    ) -> Optional[RequestResponse]:
        """Guest-facing lookup: no account needed, just the code they were given."""
        stmt = select(Request).where(
            Request.tracking_code == tracking_code, Request.deleted_at.is_(None)
        )
        result = await db.execute(stmt)
        request = result.scalars().one_or_none()
        return RequestResponse.model_validate(request) if request is not None else None

    @staticmethod
    async def read_requests(
        skip: int,
        limit: int,
        db: AsyncSession,
        department_id: Optional[str] = None,
        request_category_id: Optional[str] = None,
        request_type_id: Optional[str] = None,
        review_status: Optional[ReviewStatus] = None,
        resolution_status: Optional[ResolutionStatus] = None,
    ) -> RequestsResponse:
        """Page through requests, optionally narrowed by any of the filters.

        Every filter collapses into one .where(*conditions) call rather than
        chained .where()s, so this stays a single WHERE clause however many
        filters are active.
        """
        conditions = [Request.deleted_at.is_(None)]
        if department_id is not None:
            conditions.append(Request.department_id == department_id)
        if request_category_id is not None:
            conditions.append(Request.request_category_id == request_category_id)
        if request_type_id is not None:
            conditions.append(Request.request_type_id == request_type_id)
        if review_status is not None:
            conditions.append(Request.review_status == review_status)
        if resolution_status is not None:
            conditions.append(Request.resolution_status == resolution_status)

        total_stmt = select(func.count()).select_from(Request).where(*conditions)
        total = (await db.execute(total_stmt)).scalar() or 0

        # UUIDv7 keys sort by creation time, so the primary key index alone
        # gives a stable, chronological page without touching created_at.
        stmt = (
            select(Request)
            .where(*conditions)
            .order_by(Request.id)
            .offset(skip)
            .limit(limit)
        )
        result = await db.execute(stmt)
        requests = _REQUEST_LIST_ADAPTER.validate_python(result.scalars().all())
        return RequestsResponse(total=total, requests=requests)

    @staticmethod
    async def update_request(
        request_id: str, data: RequestUpdate, db: AsyncSession
    ) -> Optional[RequestResponse]:
        """Partial update. If review_status or resolution_status changes,
        that transition is also recorded in its history table, in the same
        commit as the request update itself.
        """
        payload = data.model_dump(exclude_unset=True)

        # These two are for the history rows only; Request has no such columns.
        changed_by_staff_id = payload.pop("changed_by_staff_id", None)
        changed_by_administrator_id = payload.pop("changed_by_administrator_id", None)

        if not payload:
            return await RequestCRUD.read_request(request_id, db)

        current = await RequestCRUD.read_request(request_id, db)
        if current is None:
            return None

        stmt = (
            update(Request)
            .where(Request.id == request_id, Request.deleted_at.is_(None))
            .values(**payload)
            .returning(Request)
        )

        try:
            result = await db.execute(stmt)
        except IntegrityError as error:
            await db.rollback()
            constraint = _constraint_name(error)
            detail = _FOREIGN_KEY_DETAILS.get(constraint, "request-invalid")
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, detail
            ) from error

        request = result.scalars().one_or_none()
        if request is None:
            await db.rollback()
            return None

        if (
            "review_status" in payload
            and payload["review_status"] != current.review_status
        ):
            await db.execute(
                insert(RequestReviewStatusHistory).values(
                    request_id=request_id,
                    status=payload["review_status"],
                    changed_by_staff_id=changed_by_staff_id,
                    changed_by_administrator_id=changed_by_administrator_id,
                )
            )

        if (
            "resolution_status" in payload
            and payload["resolution_status"] != current.resolution_status
        ):
            await db.execute(
                insert(RequestResolutionStatusHistory).values(
                    request_id=request_id,
                    status=payload["resolution_status"],
                    changed_by_staff_id=changed_by_staff_id,
                    changed_by_administrator_id=changed_by_administrator_id,
                )
            )

        await db.commit()
        return RequestResponse.model_validate(request)

    @staticmethod
    async def delete_request(request_id: str, db: AsyncSession) -> bool:
        """Soft delete. Returns False when the row is missing or already gone."""
        stmt = (
            update(Request)
            .where(Request.id == request_id, Request.deleted_at.is_(None))
            .values(deleted_at=datetime.now())
            .returning(Request.id)
        )
        result = await db.execute(stmt)
        deleted_id = result.scalar()
        await db.commit()
        return deleted_id is not None
