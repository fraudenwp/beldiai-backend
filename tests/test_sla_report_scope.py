"""GET /report/sla is scoped like every other request read: a staff member
sees their own department's compliance, an administrator the whole
municipality. Before PR #39's review it handed staff every department's
figures.
"""

from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.request import Request
from src.models.categories.sqlmodels.sla_policy import SlaPolicy


def _naive_utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


@pytest_asyncio.fixture
async def other_department(db_session: AsyncSession) -> Department:
    row = Department(name="Park Bahçe Dairesi Başkanlığı", is_active=True)
    db_session.add(row)
    await db_session.flush()
    return row


@pytest_asyncio.fixture
async def breached_requests(
    db_session: AsyncSession, department: Department, other_department: Department
) -> None:
    """One breached request in each department, against a global policy: both
    are five hours old with a one-hour target."""
    db_session.add(
        SlaPolicy(name="Genel", target_hours=1, warning_threshold_percentage=80)
    )
    created_at = _naive_utc_now() - timedelta(hours=5)
    for index, dept in enumerate((department, other_department)):
        db_session.add(
            Request(
                description="Geciken talep",
                guest_name="Test Vatandaş",
                tracking_code=f"TRK-SLASCOPE-{index}",
                department_id=dept.id,
                created_at=created_at,
            )
        )
    await db_session.flush()


@pytest.mark.asyncio
async def test_staff_sees_only_their_own_department(
    staff_client: AsyncClient, department: Department, breached_requests: None
):
    response = await staff_client.get("/report/sla")

    assert response.status_code == 200
    body = response.json()
    assert body["total_evaluated"] == 1
    assert [row["department_id"] for row in body["departments"]] == [department.id]


@pytest.mark.asyncio
async def test_administrator_sees_every_department(
    admin_client: AsyncClient,
    department: Department,
    other_department: Department,
    breached_requests: None,
):
    response = await admin_client.get("/report/sla")

    assert response.status_code == 200
    body = response.json()
    assert body["total_evaluated"] == 2
    assert {row["department_id"] for row in body["departments"]} == {
        department.id,
        other_department.id,
    }
