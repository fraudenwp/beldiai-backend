from typing import Optional

from sqlmodel import Field, SQLModel

from src.models.categories.sqlmodels.base import TableBase


class AdministratorBase(SQLModel):
    """Fields shared by the table model and the create/update schemas."""

    first_name: str = Field(max_length=100)
    last_name: str = Field(max_length=100)
    email: str = Field(max_length=255)
    is_active: bool = Field(default=True)


class Administrator(AdministratorBase, TableBase, table=True):
    """Municipality-wide operator: sees every department's requests."""

    first_name: str = Field(max_length=100, nullable=False)
    last_name: str = Field(max_length=100, nullable=False)
    email: str = Field(max_length=255, nullable=False, unique=True, index=True)
    is_active: bool = Field(default=True, nullable=False)
    password_hash: str = Field(max_length=255, nullable=False)


class AdministratorCreate(AdministratorBase):
    """Request body for creating an administrator.

    Carries the plaintext password, hashed in the crud layer. The response
    model has no password field, so it is never echoed back.
    """

    password: str = Field(min_length=8, max_length=128)


class AdministratorUpdate(SQLModel):
    """Request body for a partial update; unset fields are left untouched."""

    first_name: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=100)
    email: Optional[str] = Field(default=None, max_length=255)
    is_active: Optional[bool] = Field(default=None)
