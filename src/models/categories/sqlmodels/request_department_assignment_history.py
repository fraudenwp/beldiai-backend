from typing import TYPE_CHECKING, Optional

from sqlalchemy import CheckConstraint, Column, ForeignKey
from sqlmodel import Field, Relationship, SQLModel

from src.models.categories.sqlmodels.base import TableBase

if TYPE_CHECKING:
    from src.models.categories.sqlmodels.request import Request


class RequestDepartmentAssignmentHistoryBase(SQLModel):
    """Fields shared by the table model and the create/update schemas."""

    request_id: str
    department_id: str
    changed_by_staff_id: Optional[str] = None
    changed_by_administrator_id: Optional[str] = None


class RequestDepartmentAssignmentHistory(
    RequestDepartmentAssignmentHistoryBase, TableBase, table=True
):
    """Audit trail of every department a request has been routed to."""

    __table_args__ = (
        CheckConstraint(
            "NOT (changed_by_staff_id IS NOT NULL "
            "AND changed_by_administrator_id IS NOT NULL)",
            name="ck_assignment_history_single_changer",
        ),
    )

    request_id: str = Field(
        sa_column=Column(
            ForeignKey("request.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    department_id: str = Field(
        sa_column=Column(
            ForeignKey("department.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
    )

    changed_by_staff_id: Optional[str] = Field(
        default=None,
        sa_column=Column(
            ForeignKey("departmentstaff.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    changed_by_administrator_id: Optional[str] = Field(
        default=None,
        sa_column=Column(
            ForeignKey("administrator.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )

    request: "Request" = Relationship(
        back_populates="department_assignment_history",
        sa_relationship_kwargs=dict(lazy="noload"),
    )


class RequestDepartmentAssignmentHistoryCreate(RequestDepartmentAssignmentHistoryBase):
    """Request body for recording a department assignment."""


class RequestDepartmentAssignmentHistoryUpdate(SQLModel):
    """Request body for a partial update; unset fields are left untouched."""

    department_id: Optional[str] = Field(default=None)
