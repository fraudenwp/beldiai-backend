"""Data access layer: async database operations for requestnotification."""

import logging
from datetime import datetime
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func, insert, select, update

from src.constants.notification_channel import NotificationChannel
from src.constants.notification_event_type import NotificationEventType
from src.constants.notification_status import NotificationStatus
from src.models.categories.basemodels.for_sqlmodels.request_notification import (
    RequestNotificationResponse,
)
from src.models.categories.basemodels.response.request_notification import (
    RequestNotificationsResponse,
)
from src.models.categories.sqlmodels.request_notification import (
    RequestNotification,
)

logger = logging.getLogger(__name__)


class RequestNotificationCRUD:
    """Audit operations and idempotency guards for citizen notifications."""

    @staticmethod
    async def get_by_idempotency_key(
        idempotency_key: str,
        db: AsyncSession,
    ) -> Optional[RequestNotification]:
        """Fetch a notification record by its unique idempotency key."""
        result = await db.execute(
            select(RequestNotification).where(
                RequestNotification.idempotency_key == idempotency_key,
                RequestNotification.deleted_at.is_(None),
            )
        )
        return result.scalars().first()

    @staticmethod
    async def create_or_get_pending(
        request_id: str,
        event_type: NotificationEventType,
        channel: NotificationChannel,
        recipient: Optional[str],
        subject: Optional[str],
        body_snippet: Optional[str],
        idempotency_key: str,
        db: AsyncSession,
    ) -> RequestNotification:
        """Reserve a notification row in PENDING state, or return existing if already present."""
        existing = await RequestNotificationCRUD.get_by_idempotency_key(
            idempotency_key, db
        )
        if existing:
            return existing

        try:
            result = await db.execute(
                insert(RequestNotification)
                .values(
                    request_id=request_id,
                    event_type=event_type,
                    channel=channel,
                    status=NotificationStatus.PENDING,
                    recipient=recipient,
                    subject=subject,
                    body_snippet=body_snippet,
                    idempotency_key=idempotency_key,
                )
                .returning(RequestNotification)
            )
            await db.commit()
            return result.scalars().one()
        except IntegrityError:
            await db.rollback()
            existing = await RequestNotificationCRUD.get_by_idempotency_key(
                idempotency_key, db
            )
            if existing:
                return existing
            raise

    @staticmethod
    async def mark_sent(
        notification_id: str,
        db: AsyncSession,
    ) -> Optional[RequestNotification]:
        """Mark a notification attempt as successfully delivered."""
        result = await db.execute(
            update(RequestNotification)
            .where(
                RequestNotification.id == notification_id,
                RequestNotification.deleted_at.is_(None),
            )
            .values(
                status=NotificationStatus.SENT,
                sent_at=datetime.now(),
                error_message=None,
            )
            .returning(RequestNotification)
        )
        await db.commit()
        return result.scalars().first()

    @staticmethod
    async def mark_failed(
        notification_id: str,
        error_message: str,
        db: AsyncSession,
    ) -> Optional[RequestNotification]:
        """Record a failure reason for a notification attempt."""
        result = await db.execute(
            update(RequestNotification)
            .where(
                RequestNotification.id == notification_id,
                RequestNotification.deleted_at.is_(None),
            )
            .values(
                status=NotificationStatus.FAILED,
                error_message=error_message[:1000],
            )
            .returning(RequestNotification)
        )
        await db.commit()
        return result.scalars().first()

    @staticmethod
    async def record_skipped(
        request_id: str,
        event_type: NotificationEventType,
        idempotency_key: str,
        reason: str,
        db: AsyncSession,
        channel: NotificationChannel = NotificationChannel.EMAIL,
        recipient: Optional[str] = None,
    ) -> RequestNotification:
        """Record an intentional skip (e.g. anonymous request or missing guest email)."""
        existing = await RequestNotificationCRUD.get_by_idempotency_key(
            idempotency_key, db
        )
        if existing:
            return existing

        try:
            result = await db.execute(
                insert(RequestNotification)
                .values(
                    request_id=request_id,
                    event_type=event_type,
                    channel=channel,
                    status=NotificationStatus.SKIPPED,
                    recipient=recipient,
                    error_message=reason[:1000],
                    idempotency_key=idempotency_key,
                )
                .returning(RequestNotification)
            )
            await db.commit()
            return result.scalars().one()
        except IntegrityError:
            await db.rollback()
            existing = await RequestNotificationCRUD.get_by_idempotency_key(
                idempotency_key, db
            )
            if existing:
                return existing
            raise

    @staticmethod
    async def read_notifications(
        request_id: str,
        skip: int,
        limit: int,
        db: AsyncSession,
    ) -> RequestNotificationsResponse:
        """Page through notification attempts for a given request in chronological order."""
        conditions = [
            RequestNotification.request_id == request_id,
            RequestNotification.deleted_at.is_(None),
        ]

        total = (
            await db.execute(
                select(func.count()).select_from(RequestNotification).where(*conditions)
            )
        ).scalar() or 0

        result = await db.execute(
            select(RequestNotification)
            .where(*conditions)
            .order_by(RequestNotification.id)
            .offset(skip)
            .limit(limit)
        )
        notifications = [
            RequestNotificationResponse.model_validate(row)
            for row in result.scalars().all()
        ]
        return RequestNotificationsResponse(total=total, notifications=notifications)
