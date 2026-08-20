from src.models.categories.basemodels.for_sqlmodels.base import ResponseBase


class RequestTypeResponse(ResponseBase):
    """Response body for a single request type."""

    name: str
