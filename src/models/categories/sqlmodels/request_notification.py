from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import Column, ForeignKey
from sqlmodel import Field, Relationship, SQLModel

from src.constants.notification_channel import NotificationChannel
from src.constants.notification_event_type import NotificationEventType
from src.constants.notification_status import NotificationStatus
from src.models.categories.sqlmodels.base import TableBase

if TYPE_CHECKING:
    from src.models.categories.sqlmodels.request import Request


class RequestNotificationBase(SQLModel):
    """Fields shared by the table model and the create/update schemas."""

    request_id: str
    event_type: NotificationEventType
    channel: NotificationChannel = Field(default=NotificationChannel.EMAIL)
    status: NotificationStatus = Field(default=NotificationStatus.PENDING)
    recipient: Optional[str] = Field(default=None, max_length=255)
    subject: Optional[str] = Field(default=None, max_length=255)
    body_snippet: Optional[str] = Field(default=None, max_length=1000)
    error_message: Optional[str] = Field(default=None, max_length=1000)
    idempotency_key: str = Field(max_length=255)
    sent_at: Optional[datetime] = None


class RequestNotification(RequestNotificationBase, TableBase, table=True):
    """Journal of every notification attempt for a citizen request."""

    request_id: str = Field(
        sa_column=Column(
            ForeignKey("request.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    event_type: NotificationEventType = Field(
        nullable=False,
        index=True,
    )
    channel: NotificationChannel = Field(
        default=NotificationChannel.EMAIL,
        nullable=False,
    )
    status: NotificationStatus = Field(
        default=NotificationStatus.PENDING,
        nullable=False,
        index=True,
    )
    recipient: Optional[str] = Field(
        default=None,
        max_length=255,
        nullable=True,
        index=True,
    )
    subject: Optional[str] = Field(
        default=None,
        max_length=255,
        nullable=True,
    )
    body_snippet: Optional[str] = Field(
        default=None,
        max_length=1000,
        nullable=True,
    )
    error_message: Optional[str] = Field(
        default=None,
        max_length=1000,
        nullable=True,
    )
    idempotency_key: str = Field(
        max_length=255,
        unique=True,
        index=True,
        nullable=False,
    )
    sent_at: Optional[datetime] = Field(
        default=None,
        nullable=True,
    )

    request: "Request" = Relationship(
        back_populates="notifications",
        sa_relationship_kwargs=dict(lazy="noload"),
    )


class RequestNotificationCreate(RequestNotificationBase):
    """Request body for creating a notification record."""


class RequestNotificationUpdate(SQLModel):
    """Request body for updating a notification record."""

    status: Optional[NotificationStatus] = Field(default=None)
    error_message: Optional[str] = Field(default=None, max_length=1000)
    sent_at: Optional[datetime] = Field(default=None)
