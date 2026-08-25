from typing import List

from pydantic import BaseModel

from src.models.categories.basemodels.for_sqlmodels.request import RequestResponse


class RequestsResponse(BaseModel):
    """Paginated list of requests.

    'total' counts every matching row, not just the page, so the client can
    size its pager without a second request.
    """

    total: int
    requests: List[RequestResponse]
