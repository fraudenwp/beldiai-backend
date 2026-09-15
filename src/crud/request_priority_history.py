"""Data access layer: async database operations for requestpriorityhistory."""

from typing import List, Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import insert, select

from src.models.categories.basemodels.for_sqlmodels.request_priority_history import (
    RequestPriorityHistoryResponse,
)
from src.models.categories.sqlmodels.request_priority_history import (
    RequestPriorityHistory,
)


class RequestPriorityHistoryCRUD:
    """Every read filters out soft-deleted rows; keys are UUIDv7 so
    order_by(id) is chronological. Mirrors
    RequestClassificationHistoryCRUD's shape -- see that class for why
    priority scoring is not just a fifth classifier_name there instead of
    its own table.
    """

    @staticmethod
    async def record(
        request_id: str,
        base_priority: int,
        final_priority: int,
        db: AsyncSession,
        predicted_urgency: Optional[int] = None,
        confidence: Optional[float] = None,
        commit: bool = True,
    ) -> RequestPriorityHistoryResponse:
        """Insert one row for one priority-scoring attempt. Never updates an
        existing row -- each attempt is its own fact, see the model
        docstring.

        `commit=False` lets a caller batch this insert into a larger
        transaction it controls (see classify_request_task, which must
        commit this together with the classification attempts and category
        it applies -- or none of them, on failure).
        """
        result = await db.execute(
            insert(RequestPriorityHistory)
            .values(
                request_id=request_id,
                base_priority=base_priority,
                predicted_urgency=predicted_urgency,
                confidence=confidence,
                final_priority=final_priority,
            )
            .returning(RequestPriorityHistory)
        )
        row = result.scalars().one()
        if commit:
            await db.commit()
        return RequestPriorityHistoryResponse.model_validate(row)

    @staticmethod
    async def read_all_by_request_id(
        request_id: str,
        db: AsyncSession,
    ) -> List[RequestPriorityHistoryResponse]:
        """Every priority-scoring attempt for a request, in chronological
        order.
        """
        result = await db.execute(
            select(RequestPriorityHistory)
            .where(
                RequestPriorityHistory.request_id == request_id,
                RequestPriorityHistory.deleted_at.is_(None),
            )
            .order_by(RequestPriorityHistory.id)
        )
        return [
            RequestPriorityHistoryResponse.model_validate(row)
            for row in result.scalars().all()
        ]
