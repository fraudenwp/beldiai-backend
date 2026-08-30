from typing import List

from pydantic import BaseModel

from src.models.categories.basemodels.for_sqlmodels.request_type import (
    RequestTypeResponse,
)


class RequestTypesResponse(BaseModel):
    """Paginated list of request types.

    `total` counts every matching row, not just the page, so the client can
    size its pager without a second request.
    """

    total: int
    request_types: List[RequestTypeResponse]
