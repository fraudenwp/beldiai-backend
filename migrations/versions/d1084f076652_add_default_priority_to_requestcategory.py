"""add default_priority to requestcategory

Revision ID: d1084f076652
Revises: cb2210f62d4a
Create Date: 2026-09-15 15:00:24.729426

Prerequisite for priority scoring (issue #20 PR 7), split out as its own
commit rather than folded into that one: RequestCategory previously had no
per-category baseline priority at all, even though data/categories.json
carries a `default_priority` (2-5) for each of its sub_categories -- that
value lives one level below the only granularity RequestCategory actually
has in this schema (there is no RequestSubCategory model; seeding creates
exactly one row per top-level category name, see
scripts/seed_categories_and_departments.py). Priority scoring needs a
single baseline per category to clip its urgency prediction around, so
this column exists to hold round(mean(sub_categories' default_priority))
-- computed and written by that same seed script, not by this migration
(a schema change and the data that fills it are different concerns; see
that script's diff for the aggregation itself).

Nullable, unindexed, no CHECK constraint tying it to [2, 5]: same
treatment as default_department_id right above it in the model -- a
category with no computed value (e.g. one with no sub_categories at all)
is not an error, just unconfigured, and this is a plain baseline value
nothing joins or filters on.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d1084f076652"
down_revision: Union[str, None] = "cb2210f62d4a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "requestcategory",
        sa.Column("default_priority", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("requestcategory", "default_priority")
