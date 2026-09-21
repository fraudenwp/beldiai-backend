"""add overridden_is_suspicious to requestclassificationhistory

Revision ID: a1c3f7e9b2d4
Revises: 94e304990efa
Create Date: 2026-09-19 10:00:00.000000

Closes the same audit gap cb2210f62d4a closed for is_spam, now for
is_suspicious (issue #20 PR 6): RequestUpdate.is_suspicious has been
PATCH-able through the generic PATCH /request/{id} body since the column
was added, but changing it left no RequestClassificationHistory row at
all -- a human could silently flip a request's suspicious flag with no
record of who did it or when.

A new nullable column on the existing OPERATOR row, not a new
classifier_name, for exactly the reasoning cb2210f62d4a already gives for
overridden_is_spam: the actor question (was this a human, and which one)
is already answered by classifier_name='OPERATOR' plus
overridden_by_staff_id/overridden_by_administrator_id; what a plain
category-shaped OPERATOR row cannot express is *what* was overridden, and
overridden_is_suspicious is simply a second kind of correction the same
row shape can carry.

Deliberately unrelated to how the *pipeline itself* decides is_suspicious:
HybridClassificationService.classify() derives that purely from the
existing SPAM_TFIDF attempt's own `confidence` (P(spam) falling in
[0.4, 0.8), see that module's docstring), which needs no extra column at
all -- this migration is only about recording a *human's* correction, the
same distinction cb2210f62d4a draws for is_spam.

No index, and no change to ck_classification_history_operator_actor: same
reasoning as overridden_is_spam's own migration -- that constraint only
ever cares about classifier_name and the two overridden_by_* actor
columns, never which content column an OPERATOR row happens to carry.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1c3f7e9b2d4"
down_revision: Union[str, None] = "94e304990efa"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "requestclassificationhistory",
        sa.Column("overridden_is_suspicious", sa.Boolean(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("requestclassificationhistory", "overridden_is_suspicious")
