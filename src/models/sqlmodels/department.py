from datetime import datetime
from sqlalchemy import DateTime, func

from sqlmodel import Field, SQLModel

class Department(SQLModel, table=True):
    __tablename__ = "departments"

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(max_length=100, unique=True, index=True, nullable=False)
    description: str | None = Field(default=None, max_length=500, nullable=True)
    is_active: bool = Field(default=True, nullable=False)
    created_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now()},
        nullable=False,
    )

