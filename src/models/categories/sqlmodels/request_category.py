from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import Column, ForeignKey
from sqlmodel import Field, Relationship, SQLModel

from src.models.categories.sqlmodels.base import TableBase

if TYPE_CHECKING:
    from src.models.categories.sqlmodels.department import Department
    from src.models.categories.sqlmodels.request import Request


class RequestCategoryBase(SQLModel):
    """Fields shared by the table model and the create/update schemas."""

    name: str = Field(max_length=100)
    default_department_id: Optional[str] = None
    default_priority: Optional[int] = Field(default=None, ge=2, le=5)


class RequestCategory(RequestCategoryBase, TableBase, table=True):
    """Subject bucket a request is classified into: street lighting, water..."""

    name: str = Field(max_length=100, unique=True, index=True, nullable=False)

    # The municipal unit a request in this category is routed to by default
    # (issue #20 hybrid classification -- see
    # src/services/hybrid_classification.py). Nullable and SET NULL on
    # delete: a category with no configured department yet, or one whose
    # department was removed, is not itself an error -- the request simply
    # stays unassigned for a human to route.
    default_department_id: Optional[str] = Field(
        default=None,
        sa_column=Column(
            ForeignKey("department.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )

    # Baseline for priority scoring (issue #20 PR 7) to clip its urgency
    # prediction around, on the same 2-5 scale as data/categories.json's
    # per-sub-category default_priority and the labeled dataset's urgency
    # column -- not Request.priority_score's own 0-100 scale, which is a
    # separate, later concern (how a 2-5 priority level maps onto that
    # range is priority scoring's decision to make, not this column's).
    # round(mean(...)) of a category's sub_categories' values, since
    # RequestCategory only exists at the top-level granularity those
    # sub_categories are grouped under -- see
    # scripts/seed_categories_and_departments.py, which computes and writes
    # this on every (idempotent) run, same as default_department_id.
    default_priority: Optional[int] = Field(default=None, ge=2, le=5, nullable=True)

    requests: List["Request"] = Relationship(
        back_populates="request_category",
        sa_relationship_kwargs=dict(lazy="noload"),
    )
    default_department: Optional["Department"] = Relationship(
        sa_relationship_kwargs=dict(lazy="noload"),
    )


class RequestCategoryCreate(RequestCategoryBase):
    """Request body for creating a request category."""


class RequestCategoryUpdate(SQLModel):
    """Request body for a partial update; unset fields are left untouched."""

    name: Optional[str] = Field(default=None, max_length=100)
    default_department_id: Optional[str] = Field(default=None)
    default_priority: Optional[int] = Field(default=None, ge=2, le=5)
