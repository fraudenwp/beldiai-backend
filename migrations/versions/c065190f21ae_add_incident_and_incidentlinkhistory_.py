"""add incident and incidentlinkhistory tables

Revision ID: c065190f21ae
Revises: a1c3f7e9b2d4
Create Date: 2026-09-23 10:00:00.000000

Issue #35 PR 1: manual incident linking. An operator groups related requests
under one Incident (src/services/incident_linking.py); automatic candidate
detection is PR 2's scope, not this migration's -- see
src/constants/incident_link_action.py's own docstring for why SUGGESTED
already exists in the enum even though nothing writes it yet.

`incident.request_category_id`/`department_id` use `ondelete="RESTRICT"`,
unlike `request`'s own identically-named columns (`SET NULL`, see
b0cb59119972) -- see the Incident model's own docstring for why: those two
columns are copied once from the first linked request and then frozen, so
they are this row's identity rather than a mutable classification that can
safely fall back to NULL.

`request.incident_id` is the mirror image, `SET NULL`: a request losing its
incident (the incident deleted, or the request simply unlinked) is not an
error the way an Incident losing its category/department would be.
"""

from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import create_index_concurrently, drop_index_concurrently

# revision identifiers, used by Alembic.
revision: str = "c065190f21ae"
down_revision: Union[str, None] = "a1c3f7e9b2d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Already exists (created in b0cb59119972); referenced here, not recreated.
resolution_status_enum = postgresql.ENUM(
    "ONGOING", "RESOLVED", "UNRESOLVED", name="resolutionstatus", create_type=False
)
incident_link_action_enum = postgresql.ENUM(
    "SUGGESTED",
    "LINKED",
    "REJECTED",
    "UNLINKED",
    name="incidentlinkaction",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    incident_link_action_enum.create(bind, checkfirst=True)

    op.create_table(
        "incident",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column(
            "request_category_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False
        ),
        sa.Column("department_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("resolution_status", resolution_status_enum, nullable=False),
        sa.Column(
            "resolution_description",
            sqlmodel.sql.sqltypes.AutoString(length=5000),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(
            ["department_id"], ["department.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["request_category_id"], ["requestcategory.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "incidentlinkhistory",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("incident_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("request_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("action", incident_link_action_enum, nullable=False),
        sa.Column(
            "changed_by_staff_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True
        ),
        sa.Column(
            "changed_by_administrator_id",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=True,
        ),
        sa.CheckConstraint(
            "(action = 'SUGGESTED' AND changed_by_staff_id IS NULL "
            "AND changed_by_administrator_id IS NULL) "
            "OR "
            "(action != 'SUGGESTED' AND "
            "((changed_by_staff_id IS NOT NULL) != (changed_by_administrator_id IS NOT NULL)))",
            name="ck_incident_link_history_actor",
        ),
        sa.ForeignKeyConstraint(
            ["changed_by_administrator_id"], ["administrator.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["changed_by_staff_id"], ["departmentstaff.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["incident_id"], ["incident.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["request_id"], ["request.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.add_column(
        "request",
        sa.Column("incident_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
    )
    op.create_foreign_key(
        "request_incident_id_fkey",
        "request",
        "incident",
        ["incident_id"],
        ["id"],
        ondelete="SET NULL",
    )

    # Indexes come last: each one commits the transaction so it can run
    # CONCURRENTLY, and the tables/columns above must already be committed.
    create_index_concurrently("ix_incident_created_at", "incident", ["created_at"])
    create_index_concurrently("ix_incident_deleted_at", "incident", ["deleted_at"])
    create_index_concurrently(
        "ix_incident_department_id", "incident", ["department_id"]
    )
    create_index_concurrently(
        "ix_incident_request_category_id", "incident", ["request_category_id"]
    )
    create_index_concurrently(
        "ix_incident_resolution_status", "incident", ["resolution_status"]
    )
    create_index_concurrently(
        "ix_incidentlinkhistory_action", "incidentlinkhistory", ["action"]
    )
    create_index_concurrently(
        "ix_incidentlinkhistory_changed_by_administrator_id",
        "incidentlinkhistory",
        ["changed_by_administrator_id"],
    )
    create_index_concurrently(
        "ix_incidentlinkhistory_changed_by_staff_id",
        "incidentlinkhistory",
        ["changed_by_staff_id"],
    )
    create_index_concurrently(
        "ix_incidentlinkhistory_created_at", "incidentlinkhistory", ["created_at"]
    )
    create_index_concurrently(
        "ix_incidentlinkhistory_deleted_at", "incidentlinkhistory", ["deleted_at"]
    )
    create_index_concurrently(
        "ix_incidentlinkhistory_incident_id", "incidentlinkhistory", ["incident_id"]
    )
    create_index_concurrently(
        "ix_incidentlinkhistory_request_id", "incidentlinkhistory", ["request_id"]
    )
    create_index_concurrently("ix_request_incident_id", "request", ["incident_id"])


def downgrade() -> None:
    drop_index_concurrently("ix_request_incident_id", table_name="request")
    drop_index_concurrently(
        "ix_incidentlinkhistory_request_id", table_name="incidentlinkhistory"
    )
    drop_index_concurrently(
        "ix_incidentlinkhistory_incident_id", table_name="incidentlinkhistory"
    )
    drop_index_concurrently(
        "ix_incidentlinkhistory_deleted_at", table_name="incidentlinkhistory"
    )
    drop_index_concurrently(
        "ix_incidentlinkhistory_created_at", table_name="incidentlinkhistory"
    )
    drop_index_concurrently(
        "ix_incidentlinkhistory_changed_by_staff_id", table_name="incidentlinkhistory"
    )
    drop_index_concurrently(
        "ix_incidentlinkhistory_changed_by_administrator_id",
        table_name="incidentlinkhistory",
    )
    drop_index_concurrently(
        "ix_incidentlinkhistory_action", table_name="incidentlinkhistory"
    )
    drop_index_concurrently("ix_incident_resolution_status", table_name="incident")
    drop_index_concurrently("ix_incident_request_category_id", table_name="incident")
    drop_index_concurrently("ix_incident_department_id", table_name="incident")
    drop_index_concurrently("ix_incident_deleted_at", table_name="incident")
    drop_index_concurrently("ix_incident_created_at", table_name="incident")

    op.drop_constraint("request_incident_id_fkey", "request", type_="foreignkey")
    op.drop_column("request", "incident_id")

    op.drop_table("incidentlinkhistory")
    op.drop_table("incident")

    bind = op.get_bind()
    incident_link_action_enum.drop(bind, checkfirst=True)
