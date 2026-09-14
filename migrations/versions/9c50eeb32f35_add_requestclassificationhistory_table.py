"""add requestclassificationhistory table

Revision ID: 9c50eeb32f35
Revises: 4329e5e0b0cc
Create Date: 2026-09-12 09:05:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import create_index_concurrently, drop_index_concurrently

# revision identifiers, used by Alembic.
revision: str = "9c50eeb32f35"
down_revision: Union[str, None] = "4329e5e0b0cc"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

classifier_name_enum = postgresql.ENUM(
    # SQLAlchemy stores a Python (str, Enum) column by member *name*, not
    # value -- e.g. reviewstatus/resolutionstatus store "PENDING"/"ONGOING",
    # not their (Turkish) .value strings. ClassifierName follows the same
    # convention: these are its member names, not its lowercase .value.
    "TFIDF",
    "LLM",
    "OPERATOR",
    "SYSTEM",
    name="classifiername",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    classifier_name_enum.create(bind, checkfirst=True)

    op.create_table(
        "requestclassificationhistory",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("request_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("classifier_name", classifier_name_enum, nullable=False),
        sa.Column(
            "predicted_category_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True
        ),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column(
            "second_predicted_category_id",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=True,
        ),
        sa.Column("second_confidence", sa.Float(), nullable=True),
        sa.Column(
            "overridden_by_staff_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True
        ),
        sa.Column(
            "overridden_by_administrator_id",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=True,
        ),
        sa.Column("error_message", sa.String(length=1000), nullable=True),
        # Unlike the single-actor histories' "not both" check, an operator
        # row must name *exactly* one actor (it is a human's action) while
        # a tfidf/llm/system row must name *neither* (it is a model's
        # output, or the pipeline itself failing -- nobody's action). See
        # the model docstring.
        sa.CheckConstraint(
            "(classifier_name = 'OPERATOR' AND "
            "((overridden_by_staff_id IS NOT NULL) != (overridden_by_administrator_id IS NOT NULL))) "
            "OR "
            "(classifier_name != 'OPERATOR' AND overridden_by_staff_id IS NULL "
            "AND overridden_by_administrator_id IS NULL)",
            name="ck_classification_history_operator_actor",
        ),
        sa.ForeignKeyConstraint(["request_id"], ["request.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["predicted_category_id"], ["requestcategory.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["second_predicted_category_id"],
            ["requestcategory.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["overridden_by_staff_id"], ["departmentstaff.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["overridden_by_administrator_id"],
            ["administrator.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    create_index_concurrently(
        "ix_requestclassificationhistory_created_at",
        "requestclassificationhistory",
        ["created_at"],
    )
    create_index_concurrently(
        "ix_requestclassificationhistory_deleted_at",
        "requestclassificationhistory",
        ["deleted_at"],
    )
    create_index_concurrently(
        "ix_requestclassificationhistory_request_id",
        "requestclassificationhistory",
        ["request_id"],
    )
    create_index_concurrently(
        "ix_requestclassificationhistory_classifier_name",
        "requestclassificationhistory",
        ["classifier_name"],
    )
    create_index_concurrently(
        "ix_requestclassificationhistory_predicted_category_id",
        "requestclassificationhistory",
        ["predicted_category_id"],
    )
    create_index_concurrently(
        "ix_requestclassificationhistory_overridden_by_staff_id",
        "requestclassificationhistory",
        ["overridden_by_staff_id"],
    )
    create_index_concurrently(
        "ix_requestclassificationhistory_overridden_by_administrator_id",
        "requestclassificationhistory",
        ["overridden_by_administrator_id"],
    )


def downgrade() -> None:
    drop_index_concurrently(
        "ix_requestclassificationhistory_overridden_by_administrator_id",
        table_name="requestclassificationhistory",
    )
    drop_index_concurrently(
        "ix_requestclassificationhistory_overridden_by_staff_id",
        table_name="requestclassificationhistory",
    )
    drop_index_concurrently(
        "ix_requestclassificationhistory_predicted_category_id",
        table_name="requestclassificationhistory",
    )
    drop_index_concurrently(
        "ix_requestclassificationhistory_classifier_name",
        table_name="requestclassificationhistory",
    )
    drop_index_concurrently(
        "ix_requestclassificationhistory_request_id",
        table_name="requestclassificationhistory",
    )
    drop_index_concurrently(
        "ix_requestclassificationhistory_deleted_at",
        table_name="requestclassificationhistory",
    )
    drop_index_concurrently(
        "ix_requestclassificationhistory_created_at",
        table_name="requestclassificationhistory",
    )

    op.drop_table("requestclassificationhistory")

    bind = op.get_bind()
    classifier_name_enum.drop(bind, checkfirst=True)
