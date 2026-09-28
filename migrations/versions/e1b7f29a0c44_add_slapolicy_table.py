"""add slapolicy table

Revision ID: e1b7f29a0c44
Revises: c065190f21ae
Create Date: 2026-09-17 00:30:00.000000

Written against 9c50eeb32f35 while the SLA branch was open; re-pointed at the
incident tables' revision on merge so the history stays a single line rather
than two heads. Nothing in this revision depends on what came before it.
"""

from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel
from alembic import op

from migrations.helpers import create_index_concurrently, drop_index_concurrently

# revision identifiers, used by Alembic.
revision: str = "e1b7f29a0c44"
down_revision: Union[str, None] = "c065190f21ae"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "slapolicy",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("department_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column(
            "request_category_id",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=True,
        ),
        sa.Column("target_hours", sa.Integer(), nullable=False),
        sa.Column(
            "warning_threshold_percentage",
            sa.Integer(),
            nullable=False,
            server_default="80",
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.ForeignKeyConstraint(
            ["department_id"], ["department.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["request_category_id"], ["requestcategory.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    create_index_concurrently("ix_slapolicy_created_at", "slapolicy", ["created_at"])
    create_index_concurrently("ix_slapolicy_deleted_at", "slapolicy", ["deleted_at"])
    create_index_concurrently(
        "ix_slapolicy_department_id", "slapolicy", ["department_id"]
    )
    create_index_concurrently(
        "ix_slapolicy_request_category_id", "slapolicy", ["request_category_id"]
    )
    create_index_concurrently("ix_slapolicy_name", "slapolicy", ["name"])
    create_index_concurrently("ix_slapolicy_is_active", "slapolicy", ["is_active"])


def downgrade() -> None:
    drop_index_concurrently("ix_slapolicy_is_active", table_name="slapolicy")
    drop_index_concurrently("ix_slapolicy_name", table_name="slapolicy")
    drop_index_concurrently("ix_slapolicy_request_category_id", table_name="slapolicy")
    drop_index_concurrently("ix_slapolicy_department_id", table_name="slapolicy")
    drop_index_concurrently("ix_slapolicy_deleted_at", table_name="slapolicy")
    drop_index_concurrently("ix_slapolicy_created_at", table_name="slapolicy")

    op.drop_table("slapolicy")
