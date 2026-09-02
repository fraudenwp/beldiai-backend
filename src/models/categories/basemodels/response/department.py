from typing import List

from pydantic import BaseModel

from src.models.categories.basemodels.for_sqlmodels.department import DepartmentResponse


class DepartmentsResponse(BaseModel):
    """Paginated list of departments.

    `total` counts every matching row, not just the page, so the client can
    size its pager without a second request.
    """

    total: int
    departments: List[DepartmentResponse]
