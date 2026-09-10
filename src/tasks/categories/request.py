"""Background work for citizen requests."""

import logging
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func, select
from taskiq import TaskiqDepends

from src.constants.env import BELEDIYE_ADI
from src.constants.notification_channel import NotificationChannel
from src.constants.notification_event_type import NotificationEventType
from src.constants.notification_status import NotificationStatus
from src.constants.resolution_status import ResolutionStatus
from src.crud.request_notification import RequestNotificationCRUD
from src.database import get_task_session
from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.request import Request
from src.models.categories.sqlmodels.user import User
from src.services.email import EmailService
from src.tasks.defaults import RETRYABLE
from src.tasks.taskiq_setup import broker, broker_schedule
from src.utils.email_templates import (
    render_department_assigned_email,
    render_request_created_email,
    render_resolution_status_email,
)

logger = logging.getLogger(__name__)


async def _deliver_request_notification(
    request: Request,
    event_type: NotificationEventType,
    idempotency_key: str,
    subject: str,
    body: str,
    db: AsyncSession,
) -> None:
    """Core delivery pipeline: handles anonymity, recipient resolution,
    idempotency checks, audit logging, and email dispatch.
    """
    if request.is_anonymous:
        await RequestNotificationCRUD.record_skipped(
            request_id=request.id,
            event_type=event_type,
            idempotency_key=idempotency_key,
            reason=(
                "Anonim talep: vatandaş kimlik ve iletişim bilgilerini "
                "gizlemeyi seçtiğinden bildirim gönderilmedi."
            ),
            db=db,
        )
        logger.info("Request %s is anonymous; notification skipped.", request.id)
        return

    recipient_email: Optional[str] = None
    if request.user_id:
        user = await db.get(User, request.user_id)
        if user and user.email:
            recipient_email = user.email
    elif request.guest_email and request.guest_email.strip():
        recipient_email = request.guest_email.strip()

    if not recipient_email:
        await RequestNotificationCRUD.record_skipped(
            request_id=request.id,
            event_type=event_type,
            idempotency_key=idempotency_key,
            reason=(
                "İletişim e-postası bulunamadı: misafir talepte e-posta "
                "adresi belirtilmediğinden bildirim gönderilmedi."
            ),
            db=db,
        )
        logger.info(
            "Request %s has no recipient email; notification skipped silently.",
            request.id,
        )
        return

    # Idempotency guard: if this exact notification has already succeeded, do nothing.
    existing = await RequestNotificationCRUD.get_by_idempotency_key(idempotency_key, db)
    if existing and existing.status == NotificationStatus.SENT:
        logger.info(
            "Notification %s was already sent; skipping duplicate.", idempotency_key
        )
        return

    notification = await RequestNotificationCRUD.create_or_get_pending(
        request_id=request.id,
        event_type=event_type,
        channel=NotificationChannel.EMAIL,
        recipient=recipient_email,
        subject=subject,
        body_snippet=body[:1000],
        idempotency_key=idempotency_key,
        db=db,
    )

    try:
        await EmailService.send_email(
            to_email=recipient_email,
            subject=subject,
            body=body,
        )
        await RequestNotificationCRUD.mark_sent(notification.id, db)
        logger.info(
            "Delivered %s notification for request %s to %s",
            event_type,
            request.id,
            recipient_email,
        )
    except Exception as exc:
        logger.error(
            "Failed delivering %s notification for request %s to %s: %s",
            event_type,
            request.id,
            recipient_email,
            exc,
        )
        await RequestNotificationCRUD.mark_failed(
            notification.id, error_message=str(exc), db=db
        )
        raise


@broker.task(**RETRYABLE)
async def notify_request_created_task(
    request_id: str,
    db: AsyncSession = TaskiqDepends(get_task_session),
) -> None:
    """Tell the citizen their request was received, with its tracking code.

    Idempotent: guarded by a unique idempotency_key in the notification table,
    so retrying on temporary transport failures will never duplicate delivery.
    """
    result = await db.execute(
        select(Request).where(Request.id == request_id, Request.deleted_at.is_(None))
    )
    request = result.scalars().first()
    if request is None:
        return

    subject, body = render_request_created_email(
        tracking_code=request.tracking_code,
        municipality_name=BELEDIYE_ADI,
    )
    idempotency_key = f"request:{request.id}:created"

    await _deliver_request_notification(
        request=request,
        event_type=NotificationEventType.REQUEST_CREATED,
        idempotency_key=idempotency_key,
        subject=subject,
        body=body,
        db=db,
    )


@broker.task(**RETRYABLE)
async def notify_request_department_assigned_task(
    request_id: str,
    department_id: str,
    db: AsyncSession = TaskiqDepends(get_task_session),
) -> None:
    """Notify the citizen when their request is routed to a municipal unit."""
    result = await db.execute(
        select(Request).where(Request.id == request_id, Request.deleted_at.is_(None))
    )
    request = result.scalars().first()
    if request is None:
        return

    dept = await db.get(Department, department_id)
    dept_name = dept.name if dept else "İlgili Birim"

    subject, body = render_department_assigned_email(
        tracking_code=request.tracking_code,
        department_name=dept_name,
        municipality_name=BELEDIYE_ADI,
    )
    idempotency_key = f"request:{request.id}:department:{department_id}"

    await _deliver_request_notification(
        request=request,
        event_type=NotificationEventType.DEPARTMENT_ASSIGNED,
        idempotency_key=idempotency_key,
        subject=subject,
        body=body,
        db=db,
    )


@broker.task(**RETRYABLE)
async def notify_request_status_changed_task(
    request_id: str,
    event_type: str,
    resolution_description: Optional[str] = None,
    db: AsyncSession = TaskiqDepends(get_task_session),
) -> None:
    """Notify the citizen when their request reaches a terminal milestone (resolved / rejected)."""
    result = await db.execute(
        select(Request).where(Request.id == request_id, Request.deleted_at.is_(None))
    )
    request = result.scalars().first()
    if request is None:
        return

    typed_event = NotificationEventType(event_type)
    is_resolved = typed_event == NotificationEventType.STATUS_RESOLVED
    subject, body = render_resolution_status_email(
        tracking_code=request.tracking_code,
        is_resolved=is_resolved,
        resolution_description=resolution_description,
        municipality_name=BELEDIYE_ADI,
    )
    idempotency_key = f"request:{request.id}:{event_type.lower()}"

    await _deliver_request_notification(
        request=request,
        event_type=typed_event,
        idempotency_key=idempotency_key,
        subject=subject,
        body=body,
        db=db,
    )


@broker_schedule.task(
    schedule=[
        # Every morning at 08:00, before the day shift starts
        {"cron": "0 8 * * *"},
    ],
    **RETRYABLE,
)
async def cron_open_request_summary(
    db: AsyncSession = TaskiqDepends(get_task_session),
) -> None:
    """Log how many requests are still open, grouped by department.

    Read-only, so it is safe to run twice — hence RETRYABLE.
    """
    result = await db.execute(
        select(Request.department_id, func.count())
        .where(
            Request.deleted_at.is_(None),
            Request.resolution_status == ResolutionStatus.ONGOING,
        )
        .group_by(Request.department_id)
    )
    for department_id, count in result.all():
        print(f"[summary] department={department_id or '(atanmamış)'} open={count}")
