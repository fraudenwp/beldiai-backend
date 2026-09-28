from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import Column, ForeignKey
from sqlmodel import Field, Relationship, SQLModel

from src.constants.resolution_status import ResolutionStatus
from src.constants.review_status import ReviewStatus
from src.models.categories.sqlmodels.base import TableBase

if TYPE_CHECKING:
    from src.models.categories.sqlmodels.department import Department
    from src.models.categories.sqlmodels.incident import Incident
    from src.models.categories.sqlmodels.petition import Petition
    from src.models.categories.sqlmodels.request_category import RequestCategory
    from src.models.categories.sqlmodels.request_classification_history import (
        RequestClassificationHistory,
    )
    from src.models.categories.sqlmodels.request_department_assignment_history import (
        RequestDepartmentAssignmentHistory,
    )
    from src.models.categories.sqlmodels.request_file import RequestFile
    from src.models.categories.sqlmodels.request_notification import (
        RequestNotification,
    )
    from src.models.categories.sqlmodels.request_priority_history import (
        RequestPriorityHistory,
    )
    from src.models.categories.sqlmodels.request_resolution_status_history import (
        RequestResolutionStatusHistory,
    )
    from src.models.categories.sqlmodels.request_review_status_history import (
        RequestReviewStatusHistory,
    )
    from src.models.categories.sqlmodels.request_type import RequestType
    from src.models.categories.sqlmodels.user import User


class RequestBase(SQLModel):
    """Citizen-supplied fields, shared by the table model and the schemas.

    System-managed fields (triage output, workflow status, tracking code) are
    declared on the table model only so they cannot be set from a create body.
    """

    user_id: Optional[str] = None
    guest_name: Optional[str] = Field(default=None, max_length=200)
    guest_email: Optional[str] = Field(default=None, max_length=255)
    request_type_id: Optional[str] = None
    request_category_id: Optional[str] = None
    department_id: Optional[str] = None
    description: str = Field(max_length=5000)
    is_anonymous: bool = Field(default=False)
    neighbourhood: Optional[str] = Field(default=None, max_length=150)
    street: Optional[str] = Field(default=None, max_length=150)


class Request(RequestBase, TableBase, table=True):
    """A complaint, request or suggestion filed by a citizen or a guest.

    `user_id` is nullable because guests may file without an account, in which
    case `guest_name`/`guest_email` carry the contact details instead.
    """

    user_id: Optional[str] = Field(
        default=None,
        sa_column=Column(
            ForeignKey("user.id", ondelete="RESTRICT"),
            nullable=True,
            index=True,
        ),
    )
    guest_name: Optional[str] = Field(default=None, max_length=200, nullable=True)
    guest_email: Optional[str] = Field(default=None, max_length=255, nullable=True)

    request_type_id: Optional[str] = Field(
        default=None,
        sa_column=Column(
            ForeignKey("requesttype.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    request_category_id: Optional[str] = Field(
        default=None,
        sa_column=Column(
            ForeignKey("requestcategory.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    department_id: Optional[str] = Field(
        default=None,
        sa_column=Column(
            ForeignKey("department.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    # Manually set by an operator linking related requests together (issue
    # #35 PR 1) -- see src/services/incident_linking.py. SET NULL, the
    # mirror image of Incident.request_category_id/department_id's own
    # RESTRICT: a request being left without an incident (its own Incident
    # deleted, or simply never linked) is not an error, unlike an Incident
    # losing the category/department that is its identity.
    incident_id: Optional[str] = Field(
        default=None,
        sa_column=Column(
            ForeignKey("incident.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )

    description: str = Field(max_length=5000, nullable=False)
    is_anonymous: bool = Field(default=False, nullable=False)
    neighbourhood: Optional[str] = Field(default=None, max_length=150, nullable=True)
    street: Optional[str] = Field(default=None, max_length=150, nullable=True)

    # Triage output, written by the analysis pipeline rather than the citizen
    # Indexed: the operator list can sort by it (RequestSortField), and an
    # unindexed sort would read and sort the whole table every page.
    priority_score: float = Field(
        default=50.0, ge=0.0, le=100.0, nullable=False, index=True
    )
    is_spam: bool = Field(default=False, nullable=False)
    is_suspicious: bool = Field(default=False, nullable=False)

    # Workflow status; both are filtered on in every operator listing
    review_status: ReviewStatus = Field(
        default=ReviewStatus.PENDING,
        nullable=False,
        index=True,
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

    tracking_code: str = Field(
        max_length=20,
        unique=True,
        index=True,
        nullable=False,
    )

    # Lookups shown on essentially every request read, so eager-loaded
    request_type: Optional["RequestType"] = Relationship(
        back_populates="requests",
        sa_relationship_kwargs=dict(lazy="selectin"),
    )
    request_category: Optional["RequestCategory"] = Relationship(
        back_populates="requests",
        sa_relationship_kwargs=dict(lazy="selectin"),
    )
    department: Optional["Department"] = Relationship(
        back_populates="requests",
        sa_relationship_kwargs=dict(lazy="selectin"),
    )
    incident: Optional["Incident"] = Relationship(
        back_populates="requests",
        sa_relationship_kwargs=dict(lazy="selectin"),
    )

    # Detail-view only: loaded explicitly with selectinload() where needed
    user: Optional["User"] = Relationship(
        back_populates="requests",
        sa_relationship_kwargs=dict(lazy="noload"),
    )
    files: List["RequestFile"] = Relationship(
        back_populates="request",
        sa_relationship_kwargs=dict(lazy="noload"),
    )
    petition: Optional["Petition"] = Relationship(
        back_populates="request",
        sa_relationship_kwargs=dict(lazy="noload"),
    )
    review_status_history: List["RequestReviewStatusHistory"] = Relationship(
        back_populates="request",
        sa_relationship_kwargs=dict(lazy="noload"),
    )
    resolution_status_history: List["RequestResolutionStatusHistory"] = Relationship(
        back_populates="request",
        sa_relationship_kwargs=dict(lazy="noload"),
    )
    department_assignment_history: List["RequestDepartmentAssignmentHistory"] = (
        Relationship(
            back_populates="request",
            sa_relationship_kwargs=dict(lazy="noload"),
        )
    )
    notifications: List["RequestNotification"] = Relationship(
        back_populates="request",
        sa_relationship_kwargs=dict(lazy="noload"),
    )
    classification_history: List["RequestClassificationHistory"] = Relationship(
        back_populates="request",
        sa_relationship_kwargs=dict(lazy="noload"),
    )
    priority_history: List["RequestPriorityHistory"] = Relationship(
        back_populates="request",
        sa_relationship_kwargs=dict(lazy="noload"),
    )


class RequestCreate(RequestBase):
    """Request body for filing a request."""


class RequestUpdate(SQLModel):
    """Request body for a partial update; unset fields are left untouched.

    Deliberately excludes description/neighbourhood/street: those are the
    citizen's own words, not staff/administrator's to edit. changed_by_*
    is also excluded -- it comes from the caller's token now, not the body.
    """

    request_type_id: Optional[str] = Field(default=None)
    request_category_id: Optional[str] = Field(default=None)
    department_id: Optional[str] = Field(default=None)
    # Corrects Request.priority_score by level (1-5), not the raw 0-100
    # score directly -- see src/services/priority_scoring.py's module
    # docstring for why the rest of the system always thinks in levels, and
    # RequestCRUD.update_request for the level -> score conversion. 1-5, not
    # 2-5: level 1 (priority_score=20) is a real point on PriorityResult's
    # own scale even though the urgency classifier's label floor makes it
    # currently unreachable through the automated pipeline -- an operator's
    # manual judgment should not be boxed into what the model can reach.
    final_priority: Optional[int] = Field(default=None, ge=1, le=5)
    is_spam: Optional[bool] = Field(default=None)
    is_suspicious: Optional[bool] = Field(default=None)
    review_status: Optional[ReviewStatus] = Field(default=None)
    resolution_status: Optional[ResolutionStatus] = Field(default=None)
    resolution_description: Optional[str] = Field(default=None, max_length=5000)
