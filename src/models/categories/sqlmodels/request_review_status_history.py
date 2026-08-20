from typing import TYPE_CHECKING, Optional

from sqlalchemy import CheckConstraint, Column, ForeignKey
from sqlmodel import Field, Relationship, SQLModel

from src.constants.review_status import ReviewStatus
from src.models.categories.sqlmodels.base import TableBase

if TYPE_CHECKING:
    from src.models.categories.sqlmodels.request import Request


class RequestReviewStatusHistoryBase(SQLModel):
    """Fields shared by the table model and the create/update schemas."""

    request_id: str
    status: ReviewStatus
    changed_by_staff_id: Optional[str] = None
    changed_by_administrator_id: Optional[str] = None


class RequestReviewStatusHistory(RequestReviewStatusHistoryBase, TableBase, table=True):
    """Audit trail of every review-status transition on a request.

    A transition is made by exactly one actor, so the check constraint rejects
    rows that name both a staff member and an administrator. The `changed_by_*`
    columns are plain audit pointers and deliberately carry no relationship —
    they are read by id, never traversed as collections.
    """

    __table_args__ = (
        CheckConstraint(
            "NOT (changed_by_staff_id IS NOT NULL "
            "AND changed_by_administrator_id IS NOT NULL)",
            name="ck_review_status_history_single_changer",
        ),
    )

    request_id: str = Field(
        sa_column=Column(
            ForeignKey("request.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    status: ReviewStatus = Field(nullable=False, index=True)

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
        back_populates="review_status_history",
        sa_relationship_kwargs=dict(lazy="noload"),
    )


class RequestReviewStatusHistoryCreate(RequestReviewStatusHistoryBase):
    """Request body for recording a review-status transition."""


class RequestReviewStatusHistoryUpdate(SQLModel):
    """Request body for a partial update; unset fields are left untouched."""

    status: Optional[ReviewStatus] = Field(default=None)
