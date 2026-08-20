from src.models.categories.basemodels.for_sqlmodels.base import ResponseBase


class AdministratorResponse(ResponseBase):
    """Response body for a single administrator."""

    first_name: str
    last_name: str
    email: str
    is_active: bool
