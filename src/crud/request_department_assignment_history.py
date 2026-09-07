"""Data access layer: async database operations for requestdepartmentassignmenthistory."""

from typing import List

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func, select

from src.models.categories.basemodels.for_sqlmodels.request_department_assignment_history import (
    RequestDepartmentAssignmentHistoryResponse,
)
from src.models.categories.basemodels.response.request_history import (
    RequestDepartmentAssignmentHistoriesResponse,
)
from src.models.categories.sqlmodels.request_department_assignment_history import (
    RequestDepartmentAssignmentHistory,
)


class RequestDepartmentAssignmentHistoryCRUD:
    """Every read filters out soft-deleted rows; keys are UUIDv7 so order_by(id) is chronological."""

    @staticmethod
    async def read_department_assignment_histories(
        request_id: str,
        skip: int,
        limit: int,
        db: AsyncSession,
    ) -> RequestDepartmentAssignmentHistoriesResponse:
        """Page through department reassignments for a given request."""
        conditions = [
            RequestDepartmentAssignmentHistory.request_id == request_id,
            RequestDepartmentAssignmentHistory.deleted_at.is_(None),
        ]

        total = (
            await db.execute(
                select(func.count())
                .select_from(RequestDepartmentAssignmentHistory)
                .where(*conditions)
            )
        ).scalar() or 0

        result = await db.execute(
            select(RequestDepartmentAssignmentHistory)
            .where(*conditions)
            .order_by(RequestDepartmentAssignmentHistory.id)
            .offset(skip)
            .limit(limit)
        )
        histories = [
            RequestDepartmentAssignmentHistoryResponse.model_validate(row)
            for row in result.scalars().all()
        ]
        return RequestDepartmentAssignmentHistoriesResponse(
            total=total, histories=histories
        )

    @staticmethod
    async def read_all_by_request_id(
        request_id: str,
        db: AsyncSession,
    ) -> List[RequestDepartmentAssignmentHistoryResponse]:
        """Fetch all non-deleted department assignment history rows for a request in chronological order."""
        result = await db.execute(
            select(RequestDepartmentAssignmentHistory)
            .where(
                RequestDepartmentAssignmentHistory.request_id == request_id,
                RequestDepartmentAssignmentHistory.deleted_at.is_(None),
            )
            .order_by(RequestDepartmentAssignmentHistory.id)
        )
        return [
            RequestDepartmentAssignmentHistoryResponse.model_validate(row)
            for row in result.scalars().all()
        ]
