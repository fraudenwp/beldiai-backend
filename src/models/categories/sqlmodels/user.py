from typing import TYPE_CHECKING, List, Optional

from pydantic import EmailStr
from sqlalchemy.dialects.postgresql import CITEXT
from sqlmodel import Field, Relationship, SQLModel

from src.models.categories.sqlmodels.base import TableBase

if TYPE_CHECKING:
    from src.models.categories.sqlmodels.request import Request


class UserBase(SQLModel):
    """Fields shared by the table model and the create/update schemas."""

    username: str = Field(min_length=3, max_length=40)
    email: EmailStr = Field(max_length=255)
    full_name: str = Field(min_length=1, max_length=255)
    is_active: bool = Field(default=True)


class User(UserBase, TableBase, table=True):
    """Citizens who file requests under their own account.

    username and email use CITEXT so lookups are case-insensitive without
    lowercasing on the way in. The citext extension is enabled by the
    initial migration.
    """

    username: str = Field(
        min_length=3,
        max_length=40,
        sa_type=CITEXT,
        unique=True,
        index=True,
        nullable=False,
    )
    email: EmailStr = Field(
        max_length=255,
        sa_type=CITEXT,
        unique=True,
        index=True,
        nullable=False,
    )
    full_name: str = Field(min_length=1, max_length=255, nullable=False)
    is_active: bool = Field(default=True, nullable=False)
    password_hash: str = Field(max_length=255, nullable=False)

    requests: List["Request"] = Relationship(
        back_populates="user",
        sa_relationship_kwargs=dict(lazy="noload"),
    )


class UserCreate(UserBase):
    """Request body for creating a user.

    Carries the plaintext password, which is hashed in the crud layer and
    never stored or echoed back -- UserResponse has no password field.
    Without this the table's non-null password_hash could never be filled,
    so no citizen account could be created at all.
    """

    password: str = Field(min_length=8, max_length=128)


class UserUpdate(SQLModel):
    """Request body for a partial update; unset fields are left untouched."""

    username: Optional[str] = Field(default=None, min_length=3, max_length=40)
    email: Optional[EmailStr] = Field(default=None, max_length=255)
    full_name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    is_active: Optional[bool] = Field(default=None)
