"""add requestpriorityhistory table

Revision ID: ec15efa6b291
Revises: d1084f076652
Create Date: 2026-09-15 16:10:00.000000

Audit trail for priority scoring (issue #20 PR 7), one row per request the
step actually ran for -- parallel to requestclassificationhistory, but its
own table rather than a shared one: this isn't a fifth "classifier_name"
value on that table, because a priority-scoring attempt isn't a
classification event in the same sense TFIDF/LLM/SPAM_TFIDF/OPERATOR rows
are (it never sets request_category_id or is_spam, doesn't compete with
those steps for "the" category, and always runs after and conditional on
one of them already having found a category). Mixing it into
requestclassificationhistory would mean every reader of that table also
having to know which columns are meaningless for which classifier_name,
which the ck_classification_history_operator_actor CHECK constraint
already has to encode once (predicted_category_id vs. classifier_name);
adding a second, unrelated fact type (priority) to the same row shape
would make that worse, not better.

No operator-correction columns yet (no overridden_by_staff_id/
overridden_by_administrator_id, no CHECK constraint) -- same reasoning as
requestclassificationhistory's own history: overridden_is_spam was added
in a later migration once operator correction of is_spam actually existed,
not provisioned upfront on a guess. Priority's operator-correction support
gets the same treatment, in its own later migration, once that feature is
actually built.
"""

from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel
from alembic import op

from migrations.helpers import create_index_concurrently, drop_index_concurrently

# revision identifiers, used by Alembic.
revision: str = "ec15efa6b291"
down_revision: Union[str, None] = "d1084f076652"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "requestpriorityhistory",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("request_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("base_priority", sa.Integer(), nullable=False),
        sa.Column("predicted_urgency", sa.Integer(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("final_priority", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["request_id"], ["request.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )

    create_index_concurrently(
        "ix_requestpriorityhistory_created_at",
        "requestpriorityhistory",
        ["created_at"],
    )
    create_index_concurrently(
        "ix_requestpriorityhistory_deleted_at",
        "requestpriorityhistory",
        ["deleted_at"],
    )
    create_index_concurrently(
        "ix_requestpriorityhistory_request_id",
        "requestpriorityhistory",
        ["request_id"],
    )


def downgrade() -> None:
    drop_index_concurrently(
        "ix_requestpriorityhistory_request_id",
        table_name="requestpriorityhistory",
    )
    drop_index_concurrently(
        "ix_requestpriorityhistory_deleted_at",
        table_name="requestpriorityhistory",
    )
    drop_index_concurrently(
        "ix_requestpriorityhistory_created_at",
        table_name="requestpriorityhistory",
    )

    op.drop_table("requestpriorityhistory")
