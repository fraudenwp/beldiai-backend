from typing import TYPE_CHECKING, Optional

from sqlalchemy import CheckConstraint, Column, ForeignKey
from sqlmodel import Field, Relationship, SQLModel

from src.constants.resolution_status import ResolutionStatus
from src.models.categories.sqlmodels.base import TableBase

if TYPE_CHECKING:
    from src.models.categories.sqlmodels.request import Request


class RequestResolutionStatusHistoryBase(SQLModel):
    """Fields shared by the table model and the create/update schemas."""

    request_id: str
    status: ResolutionStatus
    changed_by_staff_id: Optional[str] = None
    changed_by_administrator_id: Optional[str] = None


class RequestResolutionStatusHistory(
    RequestResolutionStatusHistoryBase, TableBase, table=True
):
    """Audit trail of every resolution-status transition on a request.

    Same single-actor rule as the review-status history: one transition is
    attributed to a staff member or an administrator, never both.
    """

    __table_args__ = (
        CheckConstraint(
            "NOT (changed_by_staff_id IS NOT NULL "
            "AND changed_by_administrator_id IS NOT NULL)",
            name="ck_resolution_status_history_single_changer",
        ),
    )

    request_id: str = Field(
        sa_column=Column(
            ForeignKey("request.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    status: ResolutionStatus = Field(nullable=False, index=True)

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
        back_populates="resolution_status_history",
        sa_relationship_kwargs=dict(lazy="noload"),
    )


class RequestResolutionStatusHistoryCreate(RequestResolutionStatusHistoryBase):
    """Request body for recording a resolution-status transition."""


class RequestResolutionStatusHistoryUpdate(SQLModel):
    """Request body for a partial update; unset fields are left untouched."""

    status: Optional[ResolutionStatus] = Field(default=None)
