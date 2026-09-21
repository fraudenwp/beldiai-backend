"""Data access layer: async database operations for requestclassificationhistory."""

from typing import List, Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import insert, select

from src.constants.classifier_name import ClassifierName
from src.models.categories.basemodels.for_sqlmodels.request_classification_history import (
    RequestClassificationHistoryResponse,
)
from src.models.categories.sqlmodels.request_classification_history import (
    RequestClassificationHistory,
)

# The three automatic-pipeline steps (see HybridClassificationService) --
# OPERATOR rows don't count as "the pipeline already ran" (see
# has_pipeline_attempt). SPAM_TFIDF is included even though a spam verdict
# can short-circuit the pipeline before TFIDF/LLM ever run: a request found
# to be spam has still been fully attempted, and a retry must not re-run
# (and, if the request happened not to be spam after all, re-bill the LLM
# step for) a request that already got a verdict.
_PIPELINE_CLASSIFIERS = (
    ClassifierName.SPAM_TFIDF,
    ClassifierName.TFIDF,
    ClassifierName.LLM,
)


class RequestClassificationHistoryCRUD:
    """Every read filters out soft-deleted rows; keys are UUIDv7 so
    order_by(id) is chronological.
    """

    @staticmethod
    async def record(
        request_id: str,
        classifier_name: ClassifierName,
        db: AsyncSession,
        predicted_category_id: Optional[str] = None,
        confidence: Optional[float] = None,
        second_predicted_category_id: Optional[str] = None,
        second_confidence: Optional[float] = None,
        overridden_by_staff_id: Optional[str] = None,
        overridden_by_administrator_id: Optional[str] = None,
        overridden_is_spam: Optional[bool] = None,
        overridden_is_suspicious: Optional[bool] = None,
        error_message: Optional[str] = None,
        commit: bool = True,
    ) -> RequestClassificationHistoryResponse:
        """Insert one row for one classification attempt (or operator
        override). Never updates an existing row -- each attempt is its own
        fact, see the model docstring.

        `commit=False` lets a caller batch this insert into a larger
        transaction it controls (see classify_request_task, which must
        commit every attempt row together with the category it applies --
        or neither, on failure).
        """
        result = await db.execute(
            insert(RequestClassificationHistory)
            .values(
                request_id=request_id,
                classifier_name=classifier_name,
                predicted_category_id=predicted_category_id,
                confidence=confidence,
                second_predicted_category_id=second_predicted_category_id,
                second_confidence=second_confidence,
                overridden_by_staff_id=overridden_by_staff_id,
                overridden_by_administrator_id=overridden_by_administrator_id,
                overridden_is_spam=overridden_is_spam,
                overridden_is_suspicious=overridden_is_suspicious,
                error_message=error_message,
            )
            .returning(RequestClassificationHistory)
        )
        row = result.scalars().one()
        if commit:
            await db.commit()
        return RequestClassificationHistoryResponse.model_validate(row)

    @staticmethod
    async def has_pipeline_attempt(request_id: str, db: AsyncSession) -> bool:
        """Has the hybrid pipeline (SPAM_TFIDF and/or TFIDF and/or LLM)
        already run for this request? Used as classify_request_task's
        idempotency guard, checked before any classifier call -- a retry
        must never re-run (and re-bill) the LLM step just because it also
        re-checks spam/TFIDF first.

        Deliberately ignores OPERATOR rows: a human setting the category
        directly (before or after the pipeline runs) is a different event
        and must not suppress the pipeline's own attempt.
        """
        result = await db.execute(
            select(RequestClassificationHistory.id)
            .where(
                RequestClassificationHistory.request_id == request_id,
                RequestClassificationHistory.classifier_name.in_(_PIPELINE_CLASSIFIERS),
                RequestClassificationHistory.deleted_at.is_(None),
            )
            .limit(1)
        )
        return result.scalar() is not None

    @staticmethod
    async def read_all_by_request_id(
        request_id: str,
        db: AsyncSession,
    ) -> List[RequestClassificationHistoryResponse]:
        """Every classification attempt and operator override for a request,
        in chronological order.
        """
        result = await db.execute(
            select(RequestClassificationHistory)
            .where(
                RequestClassificationHistory.request_id == request_id,
                RequestClassificationHistory.deleted_at.is_(None),
            )
            .order_by(RequestClassificationHistory.id)
        )
        return [
            RequestClassificationHistoryResponse.model_validate(row)
            for row in result.scalars().all()
        ]
