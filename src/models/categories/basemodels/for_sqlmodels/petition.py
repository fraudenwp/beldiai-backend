from src.models.categories.basemodels.for_sqlmodels.base import ResponseBase


class PetitionResponse(ResponseBase):
    """Response body for a single petition."""

    request_id: str
    content: str
