from typing import List

from pydantic import BaseModel

from src.models.categories.basemodels.for_sqlmodels.administrator import (
    AdministratorResponse,
)


class AdministratorsResponse(BaseModel):
    """Paginated list of administrators.

    `total` counts every matching row, not just the page, so the client can
    size its pager without a second request.
    """

    total: int
    administrators: List[AdministratorResponse]
