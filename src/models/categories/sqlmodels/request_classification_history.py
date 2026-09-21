from typing import TYPE_CHECKING, Optional

from sqlalchemy import CheckConstraint, Column, ForeignKey
from sqlmodel import Field, Relationship, SQLModel

from src.constants.classifier_name import ClassifierName
from src.models.categories.sqlmodels.base import TableBase

if TYPE_CHECKING:
    from src.models.categories.sqlmodels.request import Request


class RequestClassificationHistoryBase(SQLModel):
    """Fields shared by the table model and the create schema."""

    request_id: str
    classifier_name: ClassifierName
    predicted_category_id: Optional[str] = None
    confidence: Optional[float] = None
    second_predicted_category_id: Optional[str] = None
    second_confidence: Optional[float] = None
    overridden_by_staff_id: Optional[str] = None
    overridden_by_administrator_id: Optional[str] = None
    overridden_is_spam: Optional[bool] = None
    overridden_is_suspicious: Optional[bool] = None
    error_message: Optional[str] = None


class RequestClassificationHistory(
    RequestClassificationHistoryBase, TableBase, table=True
):
    """Audit trail of every classification attempt for a request -- one row
    per attempt, not per request: a request the hybrid chain falls through
    (TF-IDF abstains, LLM is tried next) leaves two rows, one per attempt
    (see src/services/hybrid_classification.py).

    `predicted_category_id` is nullable because an abstained attempt is
    still worth recording -- a request every step abstains on is exactly
    the "falls through to the operator" case the hybrid flow exists to
    handle, and the audit trail should show that plainly rather than
    leaving no trace of the attempt. `error_message` is the other reason a
    row can carry no prediction: an abstain is a clean "no category fits";
    an error_message means the attempt itself broke (API/DB failure) before
    it could even reach a yes-or-no answer -- see
    src/tasks/categories/request.py's classify_request_task.

    classifier_name=OPERATOR rows record a human setting
    Request.request_category_id and/or Request.is_spam directly
    (RequestCRUD.update_request), not a model's output. This is
    deliberately not shaped like RequestReviewStatusHistory/
    RequestResolutionStatusHistory/RequestDepartmentAssignmentHistory's
    single-human-actor CHECK constraint ("not both set", neither required):
    here the CHECK is stricter and classifier_name-dependent -- an OPERATOR
    row must name *exactly one* of
    overridden_by_staff_id/overridden_by_administrator_id (it is a human's
    action), while a TFIDF/LLM/SPAM_TFIDF/SYSTEM row must name *neither* (a
    model's output, or the pipeline itself failing, is nobody's action). A
    classification event is a different kind of fact than a status
    transition, not a variant of the same one.

    `overridden_is_spam` is the OPERATOR-only counterpart to
    `predicted_category_id`: a human correcting Request.is_spam leaves a
    trace here the same way correcting request_category_id does, rather
    than the two kinds of correction needing separate classifier_name
    values (a "SPAM_OPERATOR" alongside "OPERATOR"). Keeping both possible
    on the one OPERATOR row also means a future PATCH that corrects both
    category and spam status at once could, in principle, be recorded as a
    single row instead of two -- update_request does not do that today (it
    still writes one insert per corrected field, matching how
    department_id and request_category_id are already two separate
    inserts), but the schema does not rule it out.

    `overridden_is_suspicious` is the same idea again, for
    Request.is_suspicious (issue #20 PR 6): a third possible content column
    on the same OPERATOR row shape, not a fourth classifier_name. Unlike
    overridden_is_spam, the *pipeline's own* is_suspicious verdict needs no
    column here at all -- it is fully derivable from the SPAM_TFIDF
    attempt's own confidence (P(spam) falling in [0.4, 0.8), see
    src/services/hybrid_classification.py's module docstring), so this
    column only ever appears on an OPERATOR row, recording a human's
    correction, never a model's.
    """

    # The literal here is 'OPERATOR', ClassifierName.OPERATOR's member
    # *name* -- SQLAlchemy stores a Python (str, Enum) column by name, not
    # value (see e.g. reviewstatus/resolutionstatus, which store
    # "PENDING"/"ONGOING", not their .value strings), and ClassifierName
    # follows that same convention.
    __table_args__ = (
        CheckConstraint(
            "(classifier_name = 'OPERATOR' AND "
            "((overridden_by_staff_id IS NOT NULL) != (overridden_by_administrator_id IS NOT NULL))) "
            "OR "
            "(classifier_name != 'OPERATOR' AND overridden_by_staff_id IS NULL "
            "AND overridden_by_administrator_id IS NULL)",
            name="ck_classification_history_operator_actor",
        ),
    )

    request_id: str = Field(
        sa_column=Column(
            ForeignKey("request.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    classifier_name: ClassifierName = Field(nullable=False, index=True)
    predicted_category_id: Optional[str] = Field(
        default=None,
        sa_column=Column(
            ForeignKey("requestcategory.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    confidence: Optional[float] = Field(default=None, nullable=True)
    second_predicted_category_id: Optional[str] = Field(
        default=None,
        sa_column=Column(
            ForeignKey("requestcategory.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    second_confidence: Optional[float] = Field(default=None, nullable=True)

    overridden_by_staff_id: Optional[str] = Field(
        default=None,
        sa_column=Column(
            ForeignKey("departmentstaff.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    overridden_by_administrator_id: Optional[str] = Field(
        default=None,
        sa_column=Column(
            ForeignKey("administrator.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    # No index, same as Request.is_spam/is_suspicious/is_anonymous: this is
    # only ever read alongside a request_id filter, which already has one.
    overridden_is_spam: Optional[bool] = Field(default=None, nullable=True)
    overridden_is_suspicious: Optional[bool] = Field(default=None, nullable=True)
    error_message: Optional[str] = Field(default=None, max_length=1000, nullable=True)

    request: "Request" = Relationship(
        back_populates="classification_history",
        sa_relationship_kwargs=dict(lazy="noload"),
    )


class RequestClassificationHistoryCreate(RequestClassificationHistoryBase):
    """Constructor payload for recording one classification attempt."""
