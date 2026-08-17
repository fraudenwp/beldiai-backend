from datetime import datetime
from sqlalchemy import DateTime, func

from sqlmodel import Field, SQLModel

class Administrator(SQLModel, table=True):
    __tablename__ = "administrators"

    id: int | None = Field(default=None, primary_key=True)
    first_name: str = Field(max_length=100, nullable=False)
    last_name: str = Field(max_length=100, nullable=False)
    email: str = Field(max_length=255, nullable=False, unique=True, index=True)
    is_active: bool = Field(default=True, nullable=False)
    created_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now()},
        nullable=False,
    )