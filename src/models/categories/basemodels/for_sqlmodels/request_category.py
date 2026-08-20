from src.models.categories.basemodels.for_sqlmodels.base import ResponseBase


class RequestCategoryResponse(ResponseBase):
    """Response body for a single request category."""

    name: str
