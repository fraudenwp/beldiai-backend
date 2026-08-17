from datetime import datetime

from sqlalchemy import DateTime, func
from sqlmodel import Field, SQLModel

class Petition(SQLModel, table=True):
    __tablename__ = "petitions"

    id: int | None = Field(default=None, primary_key=True)

    request_id: int = Field(
        foreign_key="requests.id",
        ondelete="CASCADE",
        unique=True,
        nullable=False,
    )

    content: str = Field(
        nullable=False,
    )

    created_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now()},
        nullable=False,
    )

    updated_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={
            "server_default": func.now(),
            "onupdate": func.now(),
        },
        nullable=False
    )