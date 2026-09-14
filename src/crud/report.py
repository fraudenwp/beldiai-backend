"""Data access layer: aggregation queries backing the administrator's
report/stats screen. No visibility scoping here -- these are administrator-
only (enforced by the controller), so unlike RequestCRUD there's no
"staff sees only their department" concern to fold into the WHERE clause.
"""

from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.constants.resolution_status import ResolutionStatus
from src.models.categories.basemodels.response.report import (
    CategoryCount,
    DailyCount,
    DepartmentCount,
    ReportSummaryResponse,
    ResolutionStatusCount,
    ReviewStatusCount,
)
from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.request import Request
from src.models.categories.sqlmodels.request_category import RequestCategory
from src.models.categories.sqlmodels.request_resolution_status_history import (
    RequestResolutionStatusHistory,
)

# How far back the time series looks by default; the dashboard doesn't ask
# for a custom range yet, so a fixed window keeps the query and the response
# shape simple until that becomes a real requirement.
_DEFAULT_TIME_SERIES_DAYS = 30


class ReportCRUD:
    @staticmethod
    async def get_summary(
        db: AsyncSession, days: Optional[int] = None
    ) -> ReportSummaryResponse:
        window_days = days or _DEFAULT_TIME_SERIES_DAYS
        alive = Request.deleted_at.is_(None)

        total_requests = (
            await db.execute(select(func.count()).select_from(Request).where(alive))
        ).scalar() or 0

        by_department_rows = (
            await db.execute(
                select(
                    Request.department_id,
                    Department.name,
                    func.count(Request.id),
                )
                .outerjoin(Department, Department.id == Request.department_id)
                .where(alive)
                .group_by(Request.department_id, Department.name)
            )
        ).all()
        by_department = [
            DepartmentCount(department_id=dept_id, department_name=name, count=count)
            for dept_id, name, count in by_department_rows
        ]

        by_category_rows = (
            await db.execute(
                select(
                    Request.request_category_id,
                    RequestCategory.name,
                    func.count(Request.id),
                )
                .outerjoin(
                    RequestCategory,
                    RequestCategory.id == Request.request_category_id,
                )
                .where(alive)
                .group_by(Request.request_category_id, RequestCategory.name)
            )
        ).all()
        by_category = [
            CategoryCount(
                request_category_id=cat_id, request_category_name=name, count=count
            )
            for cat_id, name, count in by_category_rows
        ]

        by_review_status_rows = (
            await db.execute(
                select(Request.review_status, func.count(Request.id))
                .where(alive)
                .group_by(Request.review_status)
            )
        ).all()
        by_review_status = [
            ReviewStatusCount(status=status, count=count)
            for status, count in by_review_status_rows
        ]

        by_resolution_status_rows = (
            await db.execute(
                select(Request.resolution_status, func.count(Request.id))
                .where(alive)
                .group_by(Request.resolution_status)
            )
        ).all()
        by_resolution_status = [
            ResolutionStatusCount(status=status, count=count)
            for status, count in by_resolution_status_rows
        ]

        since = datetime.now() - timedelta(days=window_days)
        day_bucket = func.date(Request.created_at)
        requests_over_time_rows = (
            await db.execute(
                select(day_bucket, func.count(Request.id))
                .where(alive, Request.created_at >= since)
                .group_by(day_bucket)
                .order_by(day_bucket)
            )
        ).all()
        requests_over_time = [
            DailyCount(day=day, count=count) for day, count in requests_over_time_rows
        ]

        # Average time from a request's own creation to the first moment it
        # was marked RESOLVED. MIN() picks the earliest such transition per
        # request, in case a request bounced back and was resolved again later.
        first_resolved_at = (
            select(
                RequestResolutionStatusHistory.request_id,
                func.min(RequestResolutionStatusHistory.created_at).label(
                    "resolved_at"
                ),
            )
            .where(RequestResolutionStatusHistory.status == ResolutionStatus.RESOLVED)
            .group_by(RequestResolutionStatusHistory.request_id)
            .subquery()
        )
        average_seconds = (
            await db.execute(
                select(
                    func.avg(
                        func.extract(
                            "epoch",
                            first_resolved_at.c.resolved_at - Request.created_at,
                        )
                    )
                )
                .select_from(Request)
                .join(first_resolved_at, first_resolved_at.c.request_id == Request.id)
            )
        ).scalar()
        average_resolution_hours = (
            round(average_seconds / 3600, 1) if average_seconds is not None else None
        )

        return ReportSummaryResponse(
            total_requests=total_requests,
            by_department=by_department,
            by_category=by_category,
            by_review_status=by_review_status,
            by_resolution_status=by_resolution_status,
            requests_over_time=requests_over_time,
            average_resolution_hours=average_resolution_hours,
        )
