"""add overridden_is_spam to requestclassificationhistory

Revision ID: cb2210f62d4a
Revises: 75d242a68daa
Create Date: 2026-09-14 21:19:33.082815

Closes the audit gap for staff/administrator spam corrections: `is_spam` on
`request` was already settable through the generic `PATCH /request/{id}`
body (RequestUpdate.is_spam), but unlike request_category_id, changing it
left no RequestClassificationHistory row at all -- a human could silently
flip a request's spam status with no record of who did it or when.

A new nullable column rather than a new ClassifierName value (e.g. a
"SPAM_OPERATOR") because the actor question -- was this a human, and which
one -- is already fully answered by classifier_name='OPERATOR' plus
overridden_by_staff_id/overridden_by_administrator_id; what a plain
category-shaped OPERATOR row cannot express is *what* was overridden.
predicted_category_id already covers "a category was set here";
overridden_is_spam is the same idea for the other kind of correction this
endpoint can make. Keeping both possible on the OPERATOR classifier (rather
than splitting into parallel classifier names per correction type) also
leaves room for a single row to record both at once later, if an operator
ever corrects category and spam status in the same PATCH call.

No index: none of Request's own boolean flags (is_spam, is_suspicious,
is_anonymous) are indexed either, and this column is only ever read
alongside a request_id filter that already has one.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "cb2210f62d4a"
down_revision: Union[str, None] = "75d242a68daa"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "requestclassificationhistory",
        sa.Column("overridden_is_spam", sa.Boolean(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("requestclassificationhistory", "overridden_is_spam")
