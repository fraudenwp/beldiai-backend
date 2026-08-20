from typing import List

from pydantic import BaseModel

from src.models.categories.basemodels.for_sqlmodels.user import UserResponse


class UsersResponse(BaseModel):
    """Paginated list of users.

    `total` counts every matching row, not just the page, so the client can
    size its pager without a second request.
    """

    total: int
    users: List[UserResponse]
