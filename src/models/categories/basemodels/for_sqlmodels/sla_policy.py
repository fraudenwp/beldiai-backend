from typing import Optional

from src.models.categories.basemodels.for_sqlmodels.base import ResponseBase


class SlaPolicyResponse(ResponseBase):
    """Response body for a single SLA policy."""

    name: str
    description: Optional[str] = None
    department_id: Optional[str] = None
    request_category_id: Optional[str] = None
    target_hours: int
    warning_threshold_percentage: int
    is_active: bool
