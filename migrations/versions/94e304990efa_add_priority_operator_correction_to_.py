"""add priority operator correction to requestpriorityhistory

Revision ID: 94e304990efa
Revises: ec15efa6b291
Create Date: 2026-09-17 14:02:07.579141

Closes the same audit gap the previous PR closed for is_spam (see
cb2210f62d4a): Request.priority_score was already settable through the
generic PATCH /request/{id} body, but nothing recorded who changed it or
what they changed it to. Unlike is_spam, that correction is now expressed
as a priority *level* (RequestUpdate.final_priority, 1-5), not the raw
0-100 score -- see the model/service docstrings for why the rest of the
system always thinks in levels.

RequestPriorityHistory has no classifier_name to reuse the way
RequestClassificationHistory's OPERATOR rows do (see this table's own
migration for why priority scoring isn't folded into that table at all),
so the actor columns are added here directly, one migration behind
schedule exactly as that table's own docstring said they would be: "once
that feature is actually built". `overridden_final_priority IS NOT NULL`
is the discriminator, mirroring overridden_is_spam's role on the other
table -- no separate boolean needed.

`base_priority` moves from NOT NULL to nullable: a model attempt always
has a category baseline to record, but an operator's manual correction has
no baseline to compare against (they are not clipping a prediction toward
one, they are just picking a level), so forcing a value there would be
inventing one. `predicted_urgency`/`confidence` were already nullable for
the same reason (an abstained model attempt has neither). The CHECK
constraint enforces the resulting two legal shapes: a model-attempt row
(no override, must have a real base_priority) or an operator row (a real
override plus exactly one actor, must NOT carry a model's fields) -- the
same "exactly one shape or the other, never a mix" discipline
ck_classification_history_operator_actor already established.
"""

from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel
from alembic import op

from migrations.helpers import create_index_concurrently, drop_index_concurrently

# revision identifiers, used by Alembic.
revision: str = "94e304990efa"
down_revision: Union[str, None] = "ec15efa6b291"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("requestpriorityhistory", "base_priority", nullable=True)

    op.add_column(
        "requestpriorityhistory",
        sa.Column("overridden_final_priority", sa.Integer(), nullable=True),
    )
    op.add_column(
        "requestpriorityhistory",
        sa.Column(
            "overridden_by_staff_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True
        ),
    )
    op.add_column(
        "requestpriorityhistory",
        sa.Column(
            "overridden_by_administrator_id",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=True,
        ),
    )

    # Named to match Postgres' own implicit <table>_<column>_fkey convention,
    # since this schema never registers a custom naming_convention -- every
    # other FK here was declared unnamed inside a CREATE TABLE and got that
    # default name from Postgres itself.
    op.create_foreign_key(
        "requestpriorityhistory_overridden_by_staff_id_fkey",
        "requestpriorityhistory",
        "departmentstaff",
        ["overridden_by_staff_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "requestpriorityhistory_overridden_by_administrator_id_fkey",
        "requestpriorityhistory",
        "administrator",
        ["overridden_by_administrator_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_check_constraint(
        "ck_priority_history_operator_actor",
        "requestpriorityhistory",
        "(overridden_final_priority IS NOT NULL AND "
        "((overridden_by_staff_id IS NOT NULL) != (overridden_by_administrator_id IS NOT NULL)) AND "
        "base_priority IS NULL AND predicted_urgency IS NULL AND confidence IS NULL) "
        "OR "
        "(overridden_final_priority IS NULL AND overridden_by_staff_id IS NULL "
        "AND overridden_by_administrator_id IS NULL AND base_priority IS NOT NULL)",
    )

    create_index_concurrently(
        "ix_requestpriorityhistory_overridden_by_staff_id",
        "requestpriorityhistory",
        ["overridden_by_staff_id"],
    )
    create_index_concurrently(
        "ix_requestpriorityhistory_overridden_by_administrator_id",
        "requestpriorityhistory",
        ["overridden_by_administrator_id"],
    )


def downgrade() -> None:
    drop_index_concurrently(
        "ix_requestpriorityhistory_overridden_by_administrator_id",
        table_name="requestpriorityhistory",
    )
    drop_index_concurrently(
        "ix_requestpriorityhistory_overridden_by_staff_id",
        table_name="requestpriorityhistory",
    )

    op.drop_constraint(
        "ck_priority_history_operator_actor",
        "requestpriorityhistory",
        type_="check",
    )
    op.drop_constraint(
        "requestpriorityhistory_overridden_by_administrator_id_fkey",
        "requestpriorityhistory",
        type_="foreignkey",
    )
    op.drop_constraint(
        "requestpriorityhistory_overridden_by_staff_id_fkey",
        "requestpriorityhistory",
        type_="foreignkey",
    )
    op.drop_column("requestpriorityhistory", "overridden_by_administrator_id")
    op.drop_column("requestpriorityhistory", "overridden_by_staff_id")
    op.drop_column("requestpriorityhistory", "overridden_final_priority")

    # Only safe if no operator-correction rows (base_priority NULL) exist --
    # same caveat as any nullable-to-NOT-NULL downgrade; not otherwise
    # guarded here, consistent with this repo's other migrations.
    op.alter_column("requestpriorityhistory", "base_priority", nullable=False)
