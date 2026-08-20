from typing import Optional

from src.models.categories.basemodels.for_sqlmodels.base import ResponseBase


class RequestDepartmentAssignmentHistoryResponse(ResponseBase):
    """Response body for a single department assignment."""

    request_id: str
    department_id: str
    changed_by_staff_id: Optional[str] = None
    changed_by_administrator_id: Optional[str] = None
