from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import Column, ForeignKey
from sqlmodel import Field, Relationship, SQLModel

from src.constants.resolution_status import ResolutionStatus
from src.models.categories.sqlmodels.base import TableBase

if TYPE_CHECKING:
    from src.models.categories.sqlmodels.department import Department
    from src.models.categories.sqlmodels.incident_link_history import (
        IncidentLinkHistory,
    )
    from src.models.categories.sqlmodels.request import Request
    from src.models.categories.sqlmodels.request_category import RequestCategory


class IncidentBase(SQLModel):
    """Fields shared by the table model and the create/update schemas."""

    request_category_id: Optional[str] = None
    department_id: Optional[str] = None


class Incident(IncidentBase, TableBase, table=True):
    """A real-world event several requests report on (e.g. the same burst
    water pipe), manually linked together by an operator (issue #35 PR 1).
    Automatic candidate detection is PR 2's concern -- every Incident here
    exists because a human chose to create it (see
    src/services/incident_linking.py).

    `request_category_id`/`department_id` are copied from the first request
    linked into a new Incident (IncidentCRUD.create_from_request) and then
    frozen: they are not re-derived as more requests join or leave, and
    IncidentUpdate does not expose them for editing. That is also why both
    use `ondelete="RESTRICT"` rather than the `SET NULL` Request itself uses
    for the very same two columns (see migrations/versions/b0cb59119972) --
    a category or department is just Request's current classification/
    routing and can safely fall back to "none" if the row it pointed to
    disappears, but for an Incident these columns *are* its identity (which
    kind of event this is, which unit owns it). Silently going NULL under it
    would leave every request grouped under it with no explanation of why
    they were grouped at all, so deleting a category/department that an
    Incident still references is rejected instead.

    `resolution_status` reuses Request's own ResolutionStatus enum rather
    than a separate IncidentStatus -- "is this thing resolved" is exactly
    the same question for an Incident as it is for a Request, and PR 3 (not
    this one) will propagate a status change here onto every linked
    Request's own resolution_status.
    """

    request_category_id: str = Field(
        sa_column=Column(
            ForeignKey("requestcategory.id", ondelete="RESTRICT"),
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
    resolution_status: ResolutionStatus = Field(
        default=ResolutionStatus.ONGOING,
        nullable=False,
        index=True,
    )
    resolution_description: Optional[str] = Field(
        default=None,
        max_length=5000,
        nullable=True,
    )

    request_category: Optional["RequestCategory"] = Relationship(
        sa_relationship_kwargs=dict(lazy="selectin"),
    )
    department: Optional["Department"] = Relationship(
        sa_relationship_kwargs=dict(lazy="selectin"),
    )
    requests: List["Request"] = Relationship(
        back_populates="incident",
        sa_relationship_kwargs=dict(lazy="noload"),
    )
    link_history: List["IncidentLinkHistory"] = Relationship(
        back_populates="incident",
        sa_relationship_kwargs=dict(lazy="noload"),
    )


class IncidentCreate(SQLModel):
    """Request body for creating an incident from an initial request.

    Only `request_id` is accepted -- request_category_id/department_id are
    never taken from the client, they are copied from that request (see the
    table model's own docstring).
    """

    request_id: str


class IncidentUpdate(SQLModel):
    """Request body for a partial update; unset fields are left untouched.

    request_category_id/department_id are deliberately absent -- see the
    table model's own docstring on why they are frozen after creation.
    """

    resolution_status: Optional[ResolutionStatus] = Field(default=None)
    resolution_description: Optional[str] = Field(default=None, max_length=5000)
