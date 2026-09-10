"""add requestnotification table

Revision ID: b52c00a12e34
Revises: 9246feef6264
Create Date: 2026-09-10 12:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel
from sqlalchemy.dialects import postgresql

from alembic import op
from migrations.helpers import create_index_concurrently, drop_index_concurrently

# revision identifiers, used by Alembic.
revision: str = "b52c00a12e34"
down_revision: Union[str, None] = "9246feef6264"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

notification_event_type_enum = postgresql.ENUM(
    "REQUEST_CREATED",
    "DEPARTMENT_ASSIGNED",
    "STATUS_RESOLVED",
    "STATUS_UNRESOLVED",
    "STATUS_REJECTED",
    name="notificationeventtype",
    create_type=False,
)
notification_channel_enum = postgresql.ENUM(
    "EMAIL",
    "SMS",
    name="notificationchannel",
    create_type=False,
)
notification_status_enum = postgresql.ENUM(
    "PENDING",
    "SENT",
    "FAILED",
    "SKIPPED",
    name="notificationstatus",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    notification_event_type_enum.create(bind, checkfirst=True)
    notification_channel_enum.create(bind, checkfirst=True)
    notification_status_enum.create(bind, checkfirst=True)

    op.create_table(
        "requestnotification",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("request_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("event_type", notification_event_type_enum, nullable=False),
        sa.Column("channel", notification_channel_enum, nullable=False),
        sa.Column("status", notification_status_enum, nullable=False),
        sa.Column("recipient", sa.String(length=255), nullable=True),
        sa.Column("subject", sa.String(length=255), nullable=True),
        sa.Column("body_snippet", sa.String(length=1000), nullable=True),
        sa.Column("error_message", sa.String(length=1000), nullable=True),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("sent_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["request_id"], ["request.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )

    create_index_concurrently(
        "ix_requestnotification_created_at", "requestnotification", ["created_at"]
    )
    create_index_concurrently(
        "ix_requestnotification_deleted_at", "requestnotification", ["deleted_at"]
    )
    create_index_concurrently(
        "ix_requestnotification_request_id", "requestnotification", ["request_id"]
    )
    create_index_concurrently(
        "ix_requestnotification_idempotency_key",
        "requestnotification",
        ["idempotency_key"],
        unique=True,
    )
    create_index_concurrently(
        "ix_requestnotification_status", "requestnotification", ["status"]
    )
    create_index_concurrently(
        "ix_requestnotification_event_type", "requestnotification", ["event_type"]
    )
    create_index_concurrently(
        "ix_requestnotification_recipient", "requestnotification", ["recipient"]
    )


def downgrade() -> None:
    drop_index_concurrently(
        "ix_requestnotification_recipient", table_name="requestnotification"
    )
    drop_index_concurrently(
        "ix_requestnotification_event_type", table_name="requestnotification"
    )
    drop_index_concurrently(
        "ix_requestnotification_status", table_name="requestnotification"
    )
    drop_index_concurrently(
        "ix_requestnotification_idempotency_key",
        table_name="requestnotification",
    )
    drop_index_concurrently(
        "ix_requestnotification_request_id", table_name="requestnotification"
    )
    drop_index_concurrently(
        "ix_requestnotification_deleted_at", table_name="requestnotification"
    )
    drop_index_concurrently(
        "ix_requestnotification_created_at", table_name="requestnotification"
    )

    op.drop_table("requestnotification")

    bind = op.get_bind()
    notification_status_enum.drop(bind, checkfirst=True)
    notification_channel_enum.drop(bind, checkfirst=True)
    notification_event_type_enum.drop(bind, checkfirst=True)
