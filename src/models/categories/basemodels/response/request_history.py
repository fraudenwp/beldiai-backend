from typing import List

from pydantic import BaseModel

from src.models.categories.basemodels.for_sqlmodels.request_department_assignment_history import (
    RequestDepartmentAssignmentHistoryResponse,
)
from src.models.categories.basemodels.for_sqlmodels.request_resolution_status_history import (
    RequestResolutionStatusHistoryResponse,
)
from src.models.categories.basemodels.for_sqlmodels.request_review_status_history import (
    RequestReviewStatusHistoryResponse,
)


class RequestReviewStatusHistoriesResponse(BaseModel):
    """Paginated list of review-status transitions for a request."""

    total: int
    histories: List[RequestReviewStatusHistoryResponse]


class RequestResolutionStatusHistoriesResponse(BaseModel):
    """Paginated list of resolution-status transitions for a request."""

    total: int
    histories: List[RequestResolutionStatusHistoryResponse]


class RequestDepartmentAssignmentHistoriesResponse(BaseModel):
    """Paginated list of department reassignments for a request."""

    total: int
    histories: List[RequestDepartmentAssignmentHistoryResponse]


class RequestCombinedHistoryResponse(BaseModel):
    """All history records (review, resolution, and department) for a single request."""

    review_status_histories: List[RequestReviewStatusHistoryResponse]
    resolution_status_histories: List[RequestResolutionStatusHistoryResponse]
    department_assignment_histories: List[RequestDepartmentAssignmentHistoryResponse]
