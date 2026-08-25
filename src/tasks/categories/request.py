"""Background work for citizen requests."""

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func, select
from taskiq import TaskiqDepends

from src.constants.resolution_status import ResolutionStatus
from src.database import get_task_session
from src.models.categories.sqlmodels.request import Request
from src.tasks.defaults import RETRYABLE
from src.tasks.taskiq_setup import broker, broker_schedule


@broker.task()
async def notify_request_created_task(
    request_id: str,
    db: AsyncSession = TaskiqDepends(get_task_session),
) -> None:
    """Tell the citizen their request was received, with its tracking code.

    Deliberately NOT marked RETRYABLE: this ends in an SMS or e-mail, and a
    retry would send it twice. If delivery is ever made idempotent (an
    already-notified marker on the row), revisit that.
    """
    result = await db.execute(
        select(Request).where(Request.id == request_id, Request.deleted_at.is_(None))
    )
    request = result.scalars().one_or_none()
    if request is None:
        # Deleted between enqueue and pickup; nothing to notify about.
        return

    # TODO: hand off to the SMS/e-mail provider once one is wired up.
    print(f"[notify] request={request.id} tracking_code={request.tracking_code}")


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
