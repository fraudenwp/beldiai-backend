from typing import Optional

from src.constants.resolution_status import ResolutionStatus
from src.models.categories.basemodels.for_sqlmodels.base import ResponseBase


class RequestResolutionStatusHistoryResponse(ResponseBase):
    """Response body for a single resolution-status transition."""

    request_id: str
    status: ResolutionStatus
    changed_by_staff_id: Optional[str] = None
    changed_by_administrator_id: Optional[str] = None
