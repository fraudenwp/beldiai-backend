"""Data access layer: async database operations for requestreviewstatushistory."""

from typing import List

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func, select

from src.models.categories.basemodels.for_sqlmodels.request_review_status_history import (
    RequestReviewStatusHistoryResponse,
)
from src.models.categories.basemodels.response.request_history import (
    RequestReviewStatusHistoriesResponse,
)
from src.models.categories.sqlmodels.request_review_status_history import (
    RequestReviewStatusHistory,
)


class RequestReviewStatusHistoryCRUD:
    """Every read filters out soft-deleted rows; keys are UUIDv7 so order_by(id) is chronological."""

    @staticmethod
    async def read_review_status_histories(
        request_id: str,
        skip: int,
        limit: int,
        db: AsyncSession,
    ) -> RequestReviewStatusHistoriesResponse:
        """Page through review-status transitions for a given request."""
        conditions = [
            RequestReviewStatusHistory.request_id == request_id,
            RequestReviewStatusHistory.deleted_at.is_(None),
        ]

        total = (
            await db.execute(
                select(func.count())
                .select_from(RequestReviewStatusHistory)
                .where(*conditions)
            )
        ).scalar() or 0

        result = await db.execute(
            select(RequestReviewStatusHistory)
            .where(*conditions)
            .order_by(RequestReviewStatusHistory.id)
            .offset(skip)
            .limit(limit)
        )
        histories = [
            RequestReviewStatusHistoryResponse.model_validate(row)
            for row in result.scalars().all()
        ]
        return RequestReviewStatusHistoriesResponse(total=total, histories=histories)

    @staticmethod
    async def read_all_by_request_id(
        request_id: str,
        db: AsyncSession,
    ) -> List[RequestReviewStatusHistoryResponse]:
        """Fetch all non-deleted review-status history rows for a request in chronological order."""
        result = await db.execute(
            select(RequestReviewStatusHistory)
            .where(
                RequestReviewStatusHistory.request_id == request_id,
                RequestReviewStatusHistory.deleted_at.is_(None),
            )
            .order_by(RequestReviewStatusHistory.id)
        )
        return [
            RequestReviewStatusHistoryResponse.model_validate(row)
            for row in result.scalars().all()
        ]
