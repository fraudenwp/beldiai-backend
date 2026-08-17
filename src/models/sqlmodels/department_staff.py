from datetime import datetime

from sqlalchemy import DateTime, func
from sqlmodel import Field, SQLModel

class DepartmentStaff(SQLModel, table=True):
    __tablename__ = "department_staff"

    id: int | None = Field(default=None, primary_key=True)

    department_id: int = Field(
        foreign_key="departments.id",
        ondelete="RESTRICT",
        nullable=False,
    )

    first_name: str = Field(max_length=100, nullable=False)
    last_name: str = Field(max_length=100, nullable=False)
    email: str = Field(max_length=255, unique=True, index=True, nullable=False)
    phone: str | None = Field(default=None, max_length=10)

    created_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now()},
        nullable=False
    )

    


    
