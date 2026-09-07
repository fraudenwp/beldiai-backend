"""Data access layer: async database operations for requestresolutionstatushistory."""

from typing import List

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func, select

from src.models.categories.basemodels.for_sqlmodels.request_resolution_status_history import (
    RequestResolutionStatusHistoryResponse,
)
from src.models.categories.basemodels.response.request_history import (
    RequestResolutionStatusHistoriesResponse,
)
from src.models.categories.sqlmodels.request_resolution_status_history import (
    RequestResolutionStatusHistory,
)


class RequestResolutionStatusHistoryCRUD:
    """Every read filters out soft-deleted rows; keys are UUIDv7 so order_by(id) is chronological."""

    @staticmethod
    async def read_resolution_status_histories(
        request_id: str,
        skip: int,
        limit: int,
        db: AsyncSession,
    ) -> RequestResolutionStatusHistoriesResponse:
        """Page through resolution-status transitions for a given request."""
        conditions = [
            RequestResolutionStatusHistory.request_id == request_id,
            RequestResolutionStatusHistory.deleted_at.is_(None),
        ]

        total = (
            await db.execute(
                select(func.count())
                .select_from(RequestResolutionStatusHistory)
                .where(*conditions)
            )
        ).scalar() or 0

        result = await db.execute(
            select(RequestResolutionStatusHistory)
            .where(*conditions)
            .order_by(RequestResolutionStatusHistory.id)
            .offset(skip)
            .limit(limit)
        )
        histories = [
            RequestResolutionStatusHistoryResponse.model_validate(row)
            for row in result.scalars().all()
        ]
        return RequestResolutionStatusHistoriesResponse(
            total=total, histories=histories
        )

    @staticmethod
    async def read_all_by_request_id(
        request_id: str,
        db: AsyncSession,
    ) -> List[RequestResolutionStatusHistoryResponse]:
        """Fetch all non-deleted resolution-status history rows for a request in chronological order."""
        result = await db.execute(
            select(RequestResolutionStatusHistory)
            .where(
                RequestResolutionStatusHistory.request_id == request_id,
                RequestResolutionStatusHistory.deleted_at.is_(None),
            )
            .order_by(RequestResolutionStatusHistory.id)
        )
        return [
            RequestResolutionStatusHistoryResponse.model_validate(row)
            for row in result.scalars().all()
        ]
