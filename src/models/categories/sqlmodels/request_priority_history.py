from typing import TYPE_CHECKING, Optional

from sqlalchemy import Column, ForeignKey
from sqlmodel import Field, Relationship, SQLModel

from src.models.categories.sqlmodels.base import TableBase

if TYPE_CHECKING:
    from src.models.categories.sqlmodels.request import Request


class RequestPriorityHistoryBase(SQLModel):
    """Fields shared by the table model and the create schema."""

    request_id: str
    base_priority: int
    predicted_urgency: Optional[int] = None
    confidence: Optional[float] = None
    final_priority: int


class RequestPriorityHistory(RequestPriorityHistoryBase, TableBase, table=True):
    """Audit trail of every priority-scoring attempt for a request -- one row
    per attempt, mirroring RequestClassificationHistory's own "each attempt
    is its own fact" shape (see src/services/priority_scoring.py), but its
    own table rather than a new classifier_name on that one; see this
    table's migration for why.

    `base_priority` is RequestCategory.default_priority at the moment this
    ran -- captured here, not re-derived later by joining through
    request_category_id, because the category's own default_priority can
    change after the fact (an administrator editing it, or the seed script
    recomputing it -- see the commit that added that column) without this
    historical record being wrong about what the baseline actually was for
    this decision. `predicted_urgency` is nullable because the urgency
    classifier abstaining is itself worth recording, same reasoning as
    RequestClassificationHistory.predicted_category_id -- see
    priority_scoring.score_priority's own docstring for what happens to
    `final_priority` when it does (it just becomes `base_priority`, clipped
    against nothing). `confidence` is nullable for schema symmetry with
    RequestClassificationHistory's own confidence column, though in
    practice priority_scoring.predict_urgency always returns a real value
    here (TfidfClassifier.predict_with_confidence's contract): there is no
    equivalent of that table's error_message column, since a priority-
    scoring failure is not itself distinguished from any other
    classify_request_task failure -- it still lands in a SYSTEM
    RequestClassificationHistory row like any other, this table is not
    where failures get recorded.
    """

    request_id: str = Field(
        sa_column=Column(
            ForeignKey("request.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    base_priority: int = Field(nullable=False)
    predicted_urgency: Optional[int] = Field(default=None, nullable=True)
    confidence: Optional[float] = Field(default=None, nullable=True)
    final_priority: int = Field(nullable=False)

    request: "Request" = Relationship(
        back_populates="priority_history",
        sa_relationship_kwargs=dict(lazy="noload"),
    )


class RequestPriorityHistoryCreate(RequestPriorityHistoryBase):
    """Constructor payload for recording one priority-scoring attempt."""
