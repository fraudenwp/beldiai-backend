"""initial schema

Revision ID: b0cb59119972
Revises:
Create Date: 2026-08-20 11:12:37.408271

Rewritten from scratch rather than migrated onto: every primary key moved from
a serial integer to a UUIDv7 string, every table was renamed to its singular
model name, and every table gained updated_at/deleted_at. Nothing of the old
schema survived, so there was no upgrade path worth preserving.

"""

from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel
from sqlalchemy.dialects import postgresql

from alembic import op
from migrations.helpers import create_index_concurrently

# revision identifiers, used by Alembic.
revision: str = "b0cb59119972"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Shared by several tables, so the types are created once up front and the
# tables reference them with create_type=False.
review_status_enum = postgresql.ENUM(
    "PENDING", "APPROVED", "REJECTED", name="reviewstatus", create_type=False
)
resolution_status_enum = postgresql.ENUM(
    "ONGOING", "RESOLVED", "UNRESOLVED", name="resolutionstatus", create_type=False
)


def upgrade() -> None:
    # The user table's username/email columns are CITEXT
    op.execute("CREATE EXTENSION IF NOT EXISTS citext")

    bind = op.get_bind()
    review_status_enum.create(bind, checkfirst=True)
    resolution_status_enum.create(bind, checkfirst=True)

    op.create_table(
        "administrator",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column(
            "first_name", sqlmodel.sql.sqltypes.AutoString(length=100), nullable=False
        ),
        sa.Column(
            "last_name", sqlmodel.sql.sqltypes.AutoString(length=100), nullable=False
        ),
        sa.Column(
            "email", sqlmodel.sql.sqltypes.AutoString(length=255), nullable=False
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "department",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("name", sqlmodel.sql.sqltypes.AutoString(length=100), nullable=False),
        sa.Column(
            "description", sqlmodel.sql.sqltypes.AutoString(length=500), nullable=True
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "requestcategory",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("name", sqlmodel.sql.sqltypes.AutoString(length=100), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "requesttype",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("name", sqlmodel.sql.sqltypes.AutoString(length=100), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "user",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("username", postgresql.CITEXT(), nullable=False),
        sa.Column("email", postgresql.CITEXT(), nullable=False),
        sa.Column(
            "full_name", sqlmodel.sql.sqltypes.AutoString(length=255), nullable=False
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "departmentstaff",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("department_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column(
            "first_name", sqlmodel.sql.sqltypes.AutoString(length=100), nullable=False
        ),
        sa.Column(
            "last_name", sqlmodel.sql.sqltypes.AutoString(length=100), nullable=False
        ),
        sa.Column(
            "email", sqlmodel.sql.sqltypes.AutoString(length=255), nullable=False
        ),
        sa.Column("phone", sqlmodel.sql.sqltypes.AutoString(length=10), nullable=True),
        sa.ForeignKeyConstraint(
            ["department_id"], ["department.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "request",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("user_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column(
            "guest_name", sqlmodel.sql.sqltypes.AutoString(length=200), nullable=True
        ),
        sa.Column(
            "guest_email", sqlmodel.sql.sqltypes.AutoString(length=255), nullable=True
        ),
        sa.Column("request_type_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column(
            "request_category_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True
        ),
        sa.Column("department_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column(
            "description", sqlmodel.sql.sqltypes.AutoString(length=5000), nullable=False
        ),
        sa.Column("is_anonymous", sa.Boolean(), nullable=False),
        sa.Column(
            "neighbourhood", sqlmodel.sql.sqltypes.AutoString(length=150), nullable=True
        ),
        sa.Column(
            "street", sqlmodel.sql.sqltypes.AutoString(length=150), nullable=True
        ),
        sa.Column("priority_score", sa.Float(), nullable=False),
        sa.Column("is_spam", sa.Boolean(), nullable=False),
        sa.Column("is_suspicious", sa.Boolean(), nullable=False),
        sa.Column("review_status", review_status_enum, nullable=False),
        sa.Column("resolution_status", resolution_status_enum, nullable=False),
        sa.Column(
            "resolution_description",
            sqlmodel.sql.sqltypes.AutoString(length=5000),
            nullable=True,
        ),
        sa.Column(
            "tracking_code", sqlmodel.sql.sqltypes.AutoString(length=20), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["department_id"], ["department.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["request_category_id"], ["requestcategory.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["request_type_id"], ["requesttype.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "petition",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("request_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("content", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.ForeignKeyConstraint(["request_id"], ["request.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "requestdepartmentassignmenthistory",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("request_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("department_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column(
            "changed_by_staff_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True
        ),
        sa.Column(
            "changed_by_administrator_id",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=True,
        ),
        sa.CheckConstraint(
            "NOT (changed_by_staff_id IS NOT NULL AND changed_by_administrator_id IS NOT NULL)",
            name="ck_assignment_history_single_changer",
        ),
        sa.ForeignKeyConstraint(
            ["changed_by_administrator_id"], ["administrator.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["changed_by_staff_id"], ["departmentstaff.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["department_id"], ["department.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["request_id"], ["request.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "requestfile",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("request_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column(
            "file_type", sqlmodel.sql.sqltypes.AutoString(length=50), nullable=False
        ),
        sa.Column(
            "file_path", sqlmodel.sql.sqltypes.AutoString(length=500), nullable=False
        ),
        sa.ForeignKeyConstraint(["request_id"], ["request.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "requestresolutionstatushistory",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("request_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("status", resolution_status_enum, nullable=False),
        sa.Column(
            "changed_by_staff_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True
        ),
        sa.Column(
            "changed_by_administrator_id",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=True,
        ),
        sa.CheckConstraint(
            "NOT (changed_by_staff_id IS NOT NULL AND changed_by_administrator_id IS NOT NULL)",
            name="ck_resolution_status_history_single_changer",
        ),
        sa.ForeignKeyConstraint(
            ["changed_by_administrator_id"], ["administrator.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["changed_by_staff_id"], ["departmentstaff.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["request_id"], ["request.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "requestreviewstatushistory",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("request_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("status", review_status_enum, nullable=False),
        sa.Column(
            "changed_by_staff_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True
        ),
        sa.Column(
            "changed_by_administrator_id",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=True,
        ),
        sa.CheckConstraint(
            "NOT (changed_by_staff_id IS NOT NULL AND changed_by_administrator_id IS NOT NULL)",
            name="ck_review_status_history_single_changer",
        ),
        sa.ForeignKeyConstraint(
            ["changed_by_administrator_id"], ["administrator.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["changed_by_staff_id"], ["departmentstaff.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["request_id"], ["request.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )

    # Indexes come last: each one commits the transaction so it can run
    # CONCURRENTLY, and the tables above must already be committed by then.
    create_index_concurrently(
        "ix_administrator_created_at",
        "administrator",
        ["created_at"],
    )
    create_index_concurrently(
        "ix_administrator_deleted_at",
        "administrator",
        ["deleted_at"],
    )
    create_index_concurrently(
        "ix_administrator_email",
        "administrator",
        ["email"],
        unique=True,
    )
    create_index_concurrently(
        "ix_department_created_at",
        "department",
        ["created_at"],
    )
    create_index_concurrently(
        "ix_department_deleted_at",
        "department",
        ["deleted_at"],
    )
    create_index_concurrently(
        "ix_department_name",
        "department",
        ["name"],
        unique=True,
    )
    create_index_concurrently(
        "ix_requestcategory_created_at",
        "requestcategory",
        ["created_at"],
    )
    create_index_concurrently(
        "ix_requestcategory_deleted_at",
        "requestcategory",
        ["deleted_at"],
    )
    create_index_concurrently(
        "ix_requestcategory_name",
        "requestcategory",
        ["name"],
        unique=True,
    )
    create_index_concurrently(
        "ix_requesttype_created_at",
        "requesttype",
        ["created_at"],
    )
    create_index_concurrently(
        "ix_requesttype_deleted_at",
        "requesttype",
        ["deleted_at"],
    )
    create_index_concurrently(
        "ix_requesttype_name",
        "requesttype",
        ["name"],
        unique=True,
    )
    create_index_concurrently(
        "ix_user_created_at",
        "user",
        ["created_at"],
    )
    create_index_concurrently(
        "ix_user_deleted_at",
        "user",
        ["deleted_at"],
    )
    create_index_concurrently(
        "ix_user_email",
        "user",
        ["email"],
        unique=True,
    )
    create_index_concurrently(
        "ix_user_username",
        "user",
        ["username"],
        unique=True,
    )
    create_index_concurrently(
        "ix_departmentstaff_created_at",
        "departmentstaff",
        ["created_at"],
    )
    create_index_concurrently(
        "ix_departmentstaff_deleted_at",
        "departmentstaff",
        ["deleted_at"],
    )
    create_index_concurrently(
        "ix_departmentstaff_department_id",
        "departmentstaff",
        ["department_id"],
    )
    create_index_concurrently(
        "ix_departmentstaff_email",
        "departmentstaff",
        ["email"],
        unique=True,
    )
    create_index_concurrently(
        "ix_request_created_at",
        "request",
        ["created_at"],
    )
    create_index_concurrently(
        "ix_request_deleted_at",
        "request",
        ["deleted_at"],
    )
    create_index_concurrently(
        "ix_request_department_id",
        "request",
        ["department_id"],
    )
    create_index_concurrently(
        "ix_request_request_category_id",
        "request",
        ["request_category_id"],
    )
    create_index_concurrently(
        "ix_request_request_type_id",
        "request",
        ["request_type_id"],
    )
    create_index_concurrently(
        "ix_request_resolution_status",
        "request",
        ["resolution_status"],
    )
    create_index_concurrently(
        "ix_request_review_status",
        "request",
        ["review_status"],
    )
    create_index_concurrently(
        "ix_request_tracking_code",
        "request",
        ["tracking_code"],
        unique=True,
    )
    create_index_concurrently(
        "ix_request_user_id",
        "request",
        ["user_id"],
    )
    create_index_concurrently(
        "ix_petition_created_at",
        "petition",
        ["created_at"],
    )
    create_index_concurrently(
        "ix_petition_deleted_at",
        "petition",
        ["deleted_at"],
    )
    create_index_concurrently(
        "ix_petition_request_id",
        "petition",
        ["request_id"],
        unique=True,
    )
    create_index_concurrently(
        "ix_requestdepartmentassignmenthistory_changed_by_administrator_id",
        "requestdepartmentassignmenthistory",
        ["changed_by_administrator_id"],
    )
    create_index_concurrently(
        "ix_requestdepartmentassignmenthistory_changed_by_staff_id",
        "requestdepartmentassignmenthistory",
        ["changed_by_staff_id"],
    )
    create_index_concurrently(
        "ix_requestdepartmentassignmenthistory_created_at",
        "requestdepartmentassignmenthistory",
        ["created_at"],
    )
    create_index_concurrently(
        "ix_requestdepartmentassignmenthistory_deleted_at",
        "requestdepartmentassignmenthistory",
        ["deleted_at"],
    )
    create_index_concurrently(
        "ix_requestdepartmentassignmenthistory_department_id",
        "requestdepartmentassignmenthistory",
        ["department_id"],
    )
    create_index_concurrently(
        "ix_requestdepartmentassignmenthistory_request_id",
        "requestdepartmentassignmenthistory",
        ["request_id"],
    )
    create_index_concurrently(
        "ix_requestfile_created_at",
        "requestfile",
        ["created_at"],
    )
    create_index_concurrently(
        "ix_requestfile_deleted_at",
        "requestfile",
        ["deleted_at"],
    )
    create_index_concurrently(
        "ix_requestfile_request_id",
        "requestfile",
        ["request_id"],
    )
    create_index_concurrently(
        "ix_requestresolutionstatushistory_changed_by_administrator_id",
        "requestresolutionstatushistory",
        ["changed_by_administrator_id"],
    )
    create_index_concurrently(
        "ix_requestresolutionstatushistory_changed_by_staff_id",
        "requestresolutionstatushistory",
        ["changed_by_staff_id"],
    )
    create_index_concurrently(
        "ix_requestresolutionstatushistory_created_at",
        "requestresolutionstatushistory",
        ["created_at"],
    )
    create_index_concurrently(
        "ix_requestresolutionstatushistory_deleted_at",
        "requestresolutionstatushistory",
        ["deleted_at"],
    )
    create_index_concurrently(
        "ix_requestresolutionstatushistory_request_id",
        "requestresolutionstatushistory",
        ["request_id"],
    )
    create_index_concurrently(
        "ix_requestresolutionstatushistory_status",
        "requestresolutionstatushistory",
        ["status"],
    )
    create_index_concurrently(
        "ix_requestreviewstatushistory_changed_by_administrator_id",
        "requestreviewstatushistory",
        ["changed_by_administrator_id"],
    )
    create_index_concurrently(
        "ix_requestreviewstatushistory_changed_by_staff_id",
        "requestreviewstatushistory",
        ["changed_by_staff_id"],
    )
    create_index_concurrently(
        "ix_requestreviewstatushistory_created_at",
        "requestreviewstatushistory",
        ["created_at"],
    )
    create_index_concurrently(
        "ix_requestreviewstatushistory_deleted_at",
        "requestreviewstatushistory",
        ["deleted_at"],
    )
    create_index_concurrently(
        "ix_requestreviewstatushistory_request_id",
        "requestreviewstatushistory",
        ["request_id"],
    )
    create_index_concurrently(
        "ix_requestreviewstatushistory_status",
        "requestreviewstatushistory",
        ["status"],
    )


def downgrade() -> None:
    op.drop_table("requestreviewstatushistory")
    op.drop_table("requestresolutionstatushistory")
    op.drop_table("requestfile")
    op.drop_table("requestdepartmentassignmenthistory")
    op.drop_table("petition")
    op.drop_table("request")
    op.drop_table("departmentstaff")
    op.drop_table("user")
    op.drop_table("requesttype")
    op.drop_table("requestcategory")
    op.drop_table("department")
    op.drop_table("administrator")

    # Dropping the tables takes their indexes with them; the enum types
    # are not owned by any table and have to go explicitly.
    bind = op.get_bind()
    resolution_status_enum.drop(bind, checkfirst=True)
    review_status_enum.drop(bind, checkfirst=True)
