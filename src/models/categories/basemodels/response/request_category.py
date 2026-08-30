from typing import List

from pydantic import BaseModel

from src.models.categories.basemodels.for_sqlmodels.request_category import (
    RequestCategoryResponse,
)


class RequestCategoriesResponse(BaseModel):
    """Paginated list of request categories.

    `total` counts every matching row, not just the page, so the client can
    size its pager without a second request.
    """

    total: int
    request_categories: List[RequestCategoryResponse]
