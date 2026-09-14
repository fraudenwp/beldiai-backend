"""Tests for the administrator report/stats endpoint."""

from datetime import date, datetime, time, timedelta, timezone
from itertools import pairwise

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.constants.resolution_status import ResolutionStatus
from src.constants.review_status import ReviewStatus
from src.constants.role import Role
from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.request import Request
from src.models.categories.sqlmodels.request_category import RequestCategory
from src.models.categories.sqlmodels.request_resolution_status_history import (
    RequestResolutionStatusHistory,
)
from src.models.categories.sqlmodels.user import User
from src.utils.password import hash_password
from src.utils.token import create_access_token


def _naive_utc_now() -> datetime:
    """The stored timestamp format: naive, in UTC (the containers' clock)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


@pytest.mark.asyncio
async def test_report_summary_requires_auth(client: AsyncClient):
    """Anonymous requests must be rejected with 401, not a silent empty report."""
    response = await client.get("/report/summary")
    assert response.status_code == 401
    assert response.json()["detail"] == "unauthenticated"


@pytest.mark.asyncio
async def test_report_summary_forbidden_for_staff(staff_client: AsyncClient):
    """Only administrators see the report -- staff gets 403, not a filtered view."""
    response = await staff_client.get("/report/summary")
    assert response.status_code == 403
    assert response.json()["detail"] == "insufficient-role"


@pytest.mark.asyncio
async def test_report_summary_forbidden_for_citizen(
    client: AsyncClient, db_session: AsyncSession
):
    citizen = User(
        username="citizen1",
        email="citizen1@example.com",
        full_name="Citizen User",
        is_active=True,
        password_hash=hash_password("citizen-password-1"),
    )
    db_session.add(citizen)
    await db_session.flush()
    token = create_access_token(citizen.id, Role.CITIZEN)
    client.headers["Authorization"] = f"Bearer {token}"

    response = await client.get("/report/summary")
    assert response.status_code == 403
    assert response.json()["detail"] == "insufficient-role"


@pytest.mark.asyncio
async def test_report_summary_empty_database(admin_client: AsyncClient):
    """No requests at all: zero total, every breakdown an empty list, and a
    time series of zero-count days rather than a gap."""
    response = await admin_client.get("/report/summary")
    assert response.status_code == 200
    body = response.json()

    assert body["total_requests"] == 0
    assert body["by_department"] == []
    assert body["by_category"] == []
    assert body["by_review_status"] == []
    assert body["by_resolution_status"] == []
    assert len(body["requests_over_time"]) == 30
    assert all(row["count"] == 0 for row in body["requests_over_time"])
    assert body["average_resolution_hours"] is None


@pytest.mark.asyncio
async def test_report_summary_counts_by_department_and_category(
    admin_client: AsyncClient,
    db_session: AsyncSession,
    department: Department,
):
    category = RequestCategory(name="Altyapı")
    db_session.add(category)
    await db_session.flush()

    for i in range(3):
        db_session.add(
            Request(
                department_id=department.id,
                request_category_id=category.id,
                description=f"Test talebi {i}",
                guest_name="Test Vatandaş",
                tracking_code=f"TRK-REPORT-{i:04d}",
                review_status=ReviewStatus.PENDING,
                resolution_status=ResolutionStatus.ONGOING,
            )
        )
    await db_session.flush()

    response = await admin_client.get("/report/summary")
    assert response.status_code == 200
    body = response.json()

    assert body["total_requests"] == 3
    assert body["by_department"] == [
        {
            "department_id": department.id,
            "department_name": department.name,
            "count": 3,
        }
    ]
    assert body["by_category"] == [
        {
            "request_category_id": category.id,
            "request_category_name": "Altyapı",
            "count": 3,
        }
    ]


@pytest.mark.asyncio
async def test_report_summary_counts_by_status(
    admin_client: AsyncClient,
    db_session: AsyncSession,
):
    statuses = [
        (ReviewStatus.PENDING, ResolutionStatus.ONGOING),
        (ReviewStatus.PENDING, ResolutionStatus.ONGOING),
        (ReviewStatus.APPROVED, ResolutionStatus.RESOLVED),
    ]
    for i, (review, resolution) in enumerate(statuses):
        db_session.add(
            Request(
                description=f"Test talebi {i}",
                guest_name="Test Vatandaş",
                tracking_code=f"TRK-STATUS-{i:04d}",
                review_status=review,
                resolution_status=resolution,
            )
        )
    await db_session.flush()

    response = await admin_client.get("/report/summary")
    body = response.json()

    review_counts = {row["status"]: row["count"] for row in body["by_review_status"]}
    resolution_counts = {
        row["status"]: row["count"] for row in body["by_resolution_status"]
    }
    assert review_counts == {"onay bekliyor": 2, "onaylandı": 1}
    assert resolution_counts == {"devam ediyor": 2, "çözüldü": 1}


@pytest.mark.asyncio
async def test_report_summary_average_resolution_hours(
    admin_client: AsyncClient,
    db_session: AsyncSession,
):
    """A request resolved 5 hours after it was filed should report ~5.0."""
    created_at = datetime(2026, 1, 1, 8, 0, 0, tzinfo=timezone.utc)
    request = Request(
        description="Test talebi",
        guest_name="Test Vatandaş",
        tracking_code="TRK-AVG-0001",
        review_status=ReviewStatus.APPROVED,
        resolution_status=ResolutionStatus.RESOLVED,
        created_at=created_at,
    )
    db_session.add(request)
    await db_session.flush()

    resolved_at = created_at + timedelta(hours=5)
    db_session.add(
        RequestResolutionStatusHistory(
            request_id=request.id,
            status=ResolutionStatus.RESOLVED,
            created_at=resolved_at,
        )
    )
    await db_session.flush()

    response = await admin_client.get("/report/summary")
    body = response.json()

    assert body["average_resolution_hours"] == pytest.approx(5.0, abs=0.05)


@pytest.mark.asyncio
async def test_report_summary_average_ignores_soft_deleted_requests(
    admin_client: AsyncClient,
    db_session: AsyncSession,
):
    """A deleted request is gone from every other figure, so it must not
    skew the average either: only the live request's 2 hours count."""
    created_at = datetime(2026, 1, 1, 8, 0, 0, tzinfo=timezone.utc)
    kept = Request(
        description="Kalan talep",
        guest_name="Test Vatandaş",
        tracking_code="TRK-AVG-KEPT",
        review_status=ReviewStatus.APPROVED,
        resolution_status=ResolutionStatus.RESOLVED,
        created_at=created_at,
    )
    deleted = Request(
        description="Silinen talep",
        guest_name="Test Vatandaş",
        tracking_code="TRK-AVG-DELETED",
        review_status=ReviewStatus.APPROVED,
        resolution_status=ResolutionStatus.RESOLVED,
        created_at=created_at,
        deleted_at=created_at + timedelta(days=10),
    )
    db_session.add_all([kept, deleted])
    await db_session.flush()

    db_session.add_all(
        [
            RequestResolutionStatusHistory(
                request_id=kept.id,
                status=ResolutionStatus.RESOLVED,
                created_at=created_at + timedelta(hours=2),
            ),
            RequestResolutionStatusHistory(
                request_id=deleted.id,
                status=ResolutionStatus.RESOLVED,
                created_at=created_at + timedelta(hours=100),
            ),
        ]
    )
    await db_session.flush()

    body = (await admin_client.get("/report/summary")).json()

    assert body["total_requests"] == 1
    assert body["average_resolution_hours"] == pytest.approx(2.0, abs=0.05)


@pytest.mark.asyncio
async def test_report_summary_days_query_param_bounds_time_series(
    admin_client: AsyncClient,
    db_session: AsyncSession,
):
    """A request older than the requested window doesn't appear in the
    daily time series, even though it still counts toward the total."""
    old_request = Request(
        description="Eski talep",
        guest_name="Eski Vatandaş",
        tracking_code="TRK-OLD-0001",
        review_status=ReviewStatus.PENDING,
        resolution_status=ResolutionStatus.ONGOING,
        created_at=_naive_utc_now() - timedelta(days=60),
    )
    db_session.add(old_request)
    await db_session.flush()

    response = await admin_client.get("/report/summary", params={"days": 30})
    body = response.json()

    assert body["total_requests"] == 1
    assert len(body["requests_over_time"]) == 30
    assert all(row["count"] == 0 for row in body["requests_over_time"])


@pytest.mark.asyncio
async def test_report_summary_time_series_is_zero_filled(
    admin_client: AsyncClient,
    db_session: AsyncSession,
):
    """Every day of the window is listed, oldest first and consecutive, so a
    chart can plot it directly; a request filed now lands on the last day."""
    db_session.add(
        Request(
            description="Bugünkü talep",
            guest_name="Test Vatandaş",
            tracking_code="TRK-SERIES-0001",
            review_status=ReviewStatus.PENDING,
            resolution_status=ResolutionStatus.ONGOING,
            created_at=_naive_utc_now(),
        )
    )
    await db_session.flush()

    body = (await admin_client.get("/report/summary", params={"days": 7})).json()
    series = body["requests_over_time"]
    days = [date.fromisoformat(row["day"]) for row in series]

    assert len(series) == 7
    assert all(
        later - earlier == timedelta(days=1) for earlier, later in pairwise(days)
    )
    assert [row["count"] for row in series] == [0, 0, 0, 0, 0, 0, 1]


@pytest.mark.asyncio
async def test_report_summary_buckets_days_in_turkish_time(
    admin_client: AsyncClient,
    db_session: AsyncSession,
):
    """22:30 UTC is already 01:30 the next day in Turkey (UTC+3, no DST),
    and that next day is the one the municipality counts the request on."""
    utc_yesterday = datetime.now(timezone.utc).date() - timedelta(days=1)
    db_session.add(
        Request(
            description="Gece yarısından sonra açılan talep",
            guest_name="Test Vatandaş",
            tracking_code="TRK-TZ-0001",
            review_status=ReviewStatus.PENDING,
            resolution_status=ResolutionStatus.ONGOING,
            created_at=datetime.combine(utc_yesterday, time(22, 30)),
        )
    )
    await db_session.flush()

    body = (await admin_client.get("/report/summary", params={"days": 7})).json()
    counts = {row["day"]: row["count"] for row in body["requests_over_time"]}

    assert counts[(utc_yesterday + timedelta(days=1)).isoformat()] == 1
    assert counts.get(utc_yesterday.isoformat(), 0) == 0
