from typing import List

from pydantic import BaseModel

from src.models.categories.basemodels.for_sqlmodels.department_staff import (
    DepartmentStaffResponse,
)


class DepartmentStaffsResponse(BaseModel):
    """Paginated list of staff.

    `total` counts every matching row, not just the page, so the client can
    size its pager without a second request.
    """

    total: int
    staff: List[DepartmentStaffResponse]
