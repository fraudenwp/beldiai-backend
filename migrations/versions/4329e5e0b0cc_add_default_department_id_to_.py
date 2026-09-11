"""add default_department_id to requestcategory

Revision ID: 4329e5e0b0cc
Revises: b52c00a12e34
Create Date: 2026-09-12 09:00:00.000000

"""

# Autogenerate emits bare op.create_index/op.drop_index. Swap every one of them
# for the concurrent wrappers below before committing: a plain CREATE INDEX
# locks the table against writes for the whole build. See migrations/helpers.py.

from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel
from alembic import op

from migrations.helpers import create_index_concurrently, drop_index_concurrently

# revision identifiers, used by Alembic.
revision: str = "4329e5e0b0cc"
down_revision: Union[str, None] = "b52c00a12e34"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "requestcategory",
        sa.Column(
            "default_department_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True
        ),
    )
    # Named to match Postgres' own implicit <table>_<column>_fkey convention,
    # since this schema never registers a custom naming_convention -- every
    # other FK here was declared unnamed inside a CREATE TABLE and got that
    # default name from Postgres itself.
    op.create_foreign_key(
        "requestcategory_default_department_id_fkey",
        "requestcategory",
        "department",
        ["default_department_id"],
        ["id"],
        ondelete="SET NULL",
    )
    create_index_concurrently(
        "ix_requestcategory_default_department_id",
        "requestcategory",
        ["default_department_id"],
    )


def downgrade() -> None:
    drop_index_concurrently(
        "ix_requestcategory_default_department_id", table_name="requestcategory"
    )
    op.drop_constraint(
        "requestcategory_default_department_id_fkey",
        "requestcategory",
        type_="foreignkey",
    )
    op.drop_column("requestcategory", "default_department_id")
