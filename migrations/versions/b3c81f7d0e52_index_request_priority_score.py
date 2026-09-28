"""index request.priority_score

Revision ID: b3c81f7d0e52
Revises: f3a7e58b12cd
Create Date: 2026-09-28 09:20:00.000000

The operator list can now sort by priority_score (RequestSortField, added
with the sorting endpoint). Without an index that sort reads and sorts the
whole request table for every page, so the column gets the same treatment
created_at already has.
"""

from typing import Sequence, Union

from migrations.helpers import create_index_concurrently, drop_index_concurrently

# revision identifiers, used by Alembic.
revision: str = "b3c81f7d0e52"
down_revision: Union[str, None] = "f3a7e58b12cd"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    create_index_concurrently(
        "ix_request_priority_score", "request", ["priority_score"]
    )


def downgrade() -> None:
    drop_index_concurrently("ix_request_priority_score", table_name="request")
