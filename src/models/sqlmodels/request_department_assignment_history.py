from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, func
from sqlmodel import Field, SQLModel


class RequestDepartmentAssignmentHistory(SQLModel, table=True):
    __tablename__ = "request_department_assignment_history"
    __table_args__ = (
        CheckConstraint(
            "NOT (changed_by_staff_id IS NOT NULL AND changed_by_administrator_id IS NOT NULL)",
            name="ck_assignment_history_single_changer",
        ),
    )

    id: int | None = Field(default=None, primary_key=True)

    request_id: int = Field(
        foreign_key="requests.id",
        ondelete="CASCADE",
        nullable=False,
    )
    department_id: int = Field(
        foreign_key="departments.id",
        ondelete="RESTRICT",
        nullable=False,
    )

    changed_by_staff_id: int | None = Field(
        default=None,
        foreign_key="department_staff.id",
        ondelete="SET NULL",
        nullable=True,
    )
    changed_by_administrator_id: int | None = Field(
        default=None,
        foreign_key="administrators.id",
        ondelete="SET NULL",
        nullable=True,
    )

    created_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now()},
        nullable=False,
    )