from typing import Optional

from src.models.categories.basemodels.for_sqlmodels.base import ResponseBase


class DepartmentResponse(ResponseBase):
    """Response body for a single department."""

    name: str
    description: Optional[str] = None
    is_active: bool
