from typing import Optional

from src.models.categories.basemodels.for_sqlmodels.base import ResponseBase


class DepartmentStaffResponse(ResponseBase):
    """Response body for a single department staff member."""

    department_id: str
    first_name: str
    last_name: str
    email: str
    phone: Optional[str] = None
    is_active: bool
