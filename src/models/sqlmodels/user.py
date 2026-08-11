from datetime import datetime

from pydantic import EmailStr
from sqlalchemy import DateTime, func
from sqlalchemy.dialects.postgresql import CITEXT
from sqlmodel import Field

from src.models.basemodels.user import UserBase


class User(UserBase, table=True):
    """users table.

    username and email use CITEXT so lookups are case-insensitive without
    lowercasing on the way in. The citext extension is enabled by the
    initial migration.
    """

    __tablename__ = "users"

    id: int | None = Field(default=None, primary_key=True)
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
    # Filled by the database on insert, then read back via session.refresh()
    created_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now()},
        nullable=False,
    )
