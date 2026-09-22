from typing import TYPE_CHECKING, Optional

from sqlalchemy import CheckConstraint, Column, ForeignKey
from sqlmodel import Field, Relationship, SQLModel

from src.constants.incident_link_action import IncidentLinkAction
from src.models.categories.sqlmodels.base import TableBase

if TYPE_CHECKING:
    from src.models.categories.sqlmodels.incident import Incident


class IncidentLinkHistoryBase(SQLModel):
    """Fields shared by the table model and the create schema."""

    incident_id: str
    request_id: str
    action: IncidentLinkAction


class IncidentLinkHistory(IncidentLinkHistoryBase, TableBase, table=True):
    """Audit trail of every request-incident link change -- one row per
    action, mirroring RequestDepartmentAssignmentHistory's shape.

    `action` follows the same "exactly one shape or the other, never a mix"
    discipline as ck_priority_history_operator_actor /
    ck_classification_history_operator_actor: SUGGESTED (PR 2's automatic
    candidate detection, not written by this PR) names no actor -- it is a
    model's output, nobody's action -- while LINKED/REJECTED/UNLINKED are
    always a human's decision (src/services/incident_linking.py) and must
    name exactly one of changed_by_staff_id/changed_by_administrator_id.
    """

    __table_args__ = (
        CheckConstraint(
            "(action = 'SUGGESTED' AND changed_by_staff_id IS NULL "
            "AND changed_by_administrator_id IS NULL) "
            "OR "
            "(action != 'SUGGESTED' AND "
            "((changed_by_staff_id IS NOT NULL) != (changed_by_administrator_id IS NOT NULL)))",
            name="ck_incident_link_history_actor",
        ),
    )

    incident_id: str = Field(
        sa_column=Column(
            ForeignKey("incident.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    request_id: str = Field(
        sa_column=Column(
            ForeignKey("request.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    action: IncidentLinkAction = Field(nullable=False, index=True)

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

    incident: "Incident" = Relationship(
        back_populates="link_history",
        sa_relationship_kwargs=dict(lazy="noload"),
    )


class IncidentLinkHistoryCreate(IncidentLinkHistoryBase):
    """Constructor payload for recording one link/unlink action (internal use)."""
