from datetime import datetime

from pydantic import EmailStr
from sqlmodel import Field, SQLModel


class UserBase(SQLModel):
    """Fields shared by the table model and the request/response schemas."""

    username: str = Field(min_length=3, max_length=40)
    email: EmailStr = Field(max_length=255)
    full_name: str = Field(min_length=1, max_length=255)
    is_active: bool = Field(default=True)


class UserCreate(UserBase):
    """Request body for creating a user."""


class UserUpdate(SQLModel):
    """Request body for a partial update; unset fields are left untouched."""

    username: str | None = Field(default=None, min_length=3, max_length=40)
    email: EmailStr | None = Field(default=None, max_length=255)
    full_name: str | None = Field(default=None, min_length=1, max_length=255)
    is_active: bool | None = Field(default=None)


class UserRead(UserBase):
    """Response body returned to clients."""

    id: int
    created_at: datetime
