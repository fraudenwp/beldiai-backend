from pydantic import EmailStr

from src.models.categories.basemodels.for_sqlmodels.base import ResponseBase


class UserResponse(ResponseBase):
    """Response body for a single user."""

    username: str
    email: EmailStr
    full_name: str
    is_active: bool
