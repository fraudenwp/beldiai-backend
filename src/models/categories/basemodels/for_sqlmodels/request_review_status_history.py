from typing import Optional

from src.constants.review_status import ReviewStatus
from src.models.categories.basemodels.for_sqlmodels.base import ResponseBase


class RequestReviewStatusHistoryResponse(ResponseBase):
    """Response body for a single review-status transition."""

    request_id: str
    status: ReviewStatus
    changed_by_staff_id: Optional[str] = None
    changed_by_administrator_id: Optional[str] = None
