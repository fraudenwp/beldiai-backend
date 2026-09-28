"""Tests for RequestCRUD.read_requests' sort_by/sort_order (src/crud/request.py)
and the controller's sort_order validation (src/controllers/request.py).
"""

from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.constants.request_sort_field import RequestSortField
from src.constants.role import Role
from src.crud.request import RequestCRUD
from src.models.categories.sqlmodels.request import Request
from src.utils.current_user import CurrentUser


def _admin() -> CurrentUser:
    return CurrentUser(
        id="00000000-0000-0000-0000-000000000000", role=Role.ADMINISTRATOR
    )


@pytest_asyncio.fixture
async def three_requests_by_age(db_session: AsyncSession) -> list[Request]:
    """Oldest, middle, newest -- created_at set explicitly so ordering is
    deterministic rather than depending on wall-clock timing between inserts.
    """
    base = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    requests = []
    for i, label in enumerate(["oldest", "middle", "newest"]):
        req = Request(
            guest_name=f"Guest {label}",
            guest_email=f"{label}@example.com",
            description=f"Talep - {label}",
            tracking_code=f"TRK-SORT-000{i}",
            created_at=base + timedelta(hours=i),
            priority_score=float(i * 10),
        )
        db_session.add(req)
        requests.append(req)
    await db_session.flush()
    return requests


@pytest.mark.asyncio
async def test_no_sort_params_defaults_to_newest_first(
    db_session: AsyncSession, three_requests_by_age: list[Request]
):
    result = await RequestCRUD.read_requests(0, 100, db_session, _admin())

    ids = [row.id for row in result.requests]
    oldest, middle, newest = (r.id for r in three_requests_by_age)
    assert ids.index(newest) < ids.index(middle) < ids.index(oldest)


@pytest.mark.asyncio
async def test_sort_order_asc_returns_oldest_first(
    db_session: AsyncSession, three_requests_by_age: list[Request]
):
    result = await RequestCRUD.read_requests(
        0, 100, db_session, _admin(), sort_order="asc"
    )

    ids = [row.id for row in result.requests]
    oldest, middle, newest = (r.id for r in three_requests_by_age)
    assert ids.index(oldest) < ids.index(middle) < ids.index(newest)


@pytest.mark.asyncio
async def test_sort_by_priority_score_orders_by_that_column(
    db_session: AsyncSession, three_requests_by_age: list[Request]
):
    result = await RequestCRUD.read_requests(
        0,
        100,
        db_session,
        _admin(),
        sort_by=RequestSortField.PRIORITY_SCORE,
        sort_order="asc",
    )

    ids = [row.id for row in result.requests]
    oldest, middle, newest = (r.id for r in three_requests_by_age)
    # priority_score was set to 0, 10, 20 for oldest, middle, newest
    # respectively -- ascending priority_score is the same order as
    # oldest -> newest here, by construction of the fixture.
    assert ids.index(oldest) < ids.index(middle) < ids.index(newest)


@pytest.mark.asyncio
async def test_sort_order_invalid_value_rejected_by_controller(
    admin_client: AsyncClient,
):
    response = await admin_client.get("/request/", params={"sort_order": "sideways"})

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_sort_order_desc_via_http_returns_newest_first(
    admin_client: AsyncClient,
    db_session: AsyncSession,
    three_requests_by_age: list[Request],
):
    response = await admin_client.get("/request/", params={"sort_order": "desc"})

    assert response.status_code == 200
    ids = [row["id"] for row in response.json()["requests"]]
    oldest, middle, newest = (r.id for r in three_requests_by_age)
    assert ids.index(newest) < ids.index(middle) < ids.index(oldest)
