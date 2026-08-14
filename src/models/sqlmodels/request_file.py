from sqlmodel import Field, SQLModel

from datetime import datetime
from sqlalchemy import DateTime, func

class RequestFile(SQLModel, table=True):
    __tablename__ = "request_files"

    id: int | None = Field(default=None, primary_key=True)

    request_id: int = Field(
        foreign_key="requests.id",
        ondelete="CASCADE",
        nullable=False,
    )

    file_type: str = Field(
        max_length=50,
        nullable=False
    )

    file_path: str = Field(
        max_length=500,
        nullable=False
    )

    created_at: datetime | None = Field(
    default=None,
    sa_type=DateTime(timezone=True),
    sa_column_kwargs={"server_default": func.now()},
    nullable=False,
)