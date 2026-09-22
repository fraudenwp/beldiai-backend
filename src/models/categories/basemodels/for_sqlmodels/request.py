from typing import Optional

from src.constants.resolution_status import ResolutionStatus
from src.constants.review_status import ReviewStatus
from src.models.categories.basemodels.for_sqlmodels.base import ResponseBase


class RequestResponse(ResponseBase):
    """Response body for a single request."""

    user_id: Optional[str] = None
    guest_name: Optional[str] = None
    guest_email: Optional[str] = None
    request_type_id: Optional[str] = None
    request_category_id: Optional[str] = None
    department_id: Optional[str] = None
    incident_id: Optional[str] = None
    description: str
    is_anonymous: bool
    neighbourhood: Optional[str] = None
    street: Optional[str] = None
    priority_score: float
    is_spam: bool
    is_suspicious: bool
    review_status: ReviewStatus
    resolution_status: ResolutionStatus
    resolution_description: Optional[str] = None
    tracking_code: str
