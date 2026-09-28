from typing import Optional

from src.constants.resolution_status import ResolutionStatus
from src.models.categories.basemodels.for_sqlmodels.base import ResponseBase


class IncidentResponse(ResponseBase):
    """Response body for a single incident."""

    request_category_id: str
    department_id: str
    resolution_status: ResolutionStatus
    resolution_description: Optional[str] = None
