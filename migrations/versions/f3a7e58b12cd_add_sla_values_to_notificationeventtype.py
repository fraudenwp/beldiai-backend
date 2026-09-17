"""add sla values to notificationeventtype enum

Revision ID: f3a7e58b12cd
Revises: e1b7f29a0c44
Create Date: 2026-09-17 16:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f3a7e58b12cd"
down_revision: Union[str, None] = "e1b7f29a0c44"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute(
            "ALTER TYPE notificationeventtype ADD VALUE IF NOT EXISTS 'SLA_WARNING'"
        )
        op.execute(
            "ALTER TYPE notificationeventtype ADD VALUE IF NOT EXISTS 'SLA_BREACH_STAFF'"
        )
        op.execute(
            "ALTER TYPE notificationeventtype ADD VALUE IF NOT EXISTS 'SLA_BREACH_ADMIN'"
        )


def downgrade() -> None:
    # PostgreSQL does not safely support removing enum values without recreating the type.
    pass
