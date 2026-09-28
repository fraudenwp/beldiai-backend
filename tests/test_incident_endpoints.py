"""HTTP-level authorization tests for the incident endpoints and the
request-linking endpoints (issue #35 PR 1) -- README's "new endpoints get
HTTP-level authorization tests" rule, mirroring
tests/test_request_priority_correction.py's own authorization section.
"""

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.constants.role import Role
from src.models.categories.sqlmodels.administrator import Administrator
from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.department_staff import DepartmentStaff
from src.models.categories.sqlmodels.request import Request
from src.models.categories.sqlmodels.request_category import RequestCategory
from src.models.categories.sqlmodels.user import User
from src.services import incident_linking
from src.utils.current_user import CurrentUser
from src.utils.password import hash_password
from src.utils.token import create_access_token


@pytest_asyncio.fixture
async def administrator(db_session: AsyncSession) -> Administrator:
    admin = Administrator(
        first_name="Test",
        last_name="Administrator",
        email="incident-endpoint-admin@example.com",
        password_hash=hash_password("test-password-123"),
    )
    db_session.add(admin)
    await db_session.flush()
    return admin


@pytest_asyncio.fixture
async def citizen_client(client: AsyncClient, db_session: AsyncSession) -> AsyncClient:
    citizen = User(
        username="incident-endpoint-citizen",
        email="incident-endpoint-citizen@example.com",
        full_name="Citizen User",
        is_active=True,
        password_hash=hash_password("citizen-password-1"),
    )
    db_session.add(citizen)
    await db_session.flush()

    token = create_access_token(citizen.id, Role.CITIZEN)
    client.headers["Authorization"] = f"Bearer {token}"
    return client


@pytest_asyncio.fixture
async def category(db_session: AsyncSession) -> RequestCategory:
    cat = RequestCategory(name="Incident Endpoint Test Category")
    db_session.add(cat)
    await db_session.flush()
    return cat


@pytest_asyncio.fixture
async def other_department(db_session: AsyncSession) -> Department:
    dept = Department(name="Other Incident Endpoint Department", is_active=True)
    db_session.add(dept)
    await db_session.flush()
    return dept


@pytest_asyncio.fixture
async def other_department_staff_client(
    client: AsyncClient, db_session: AsyncSession, other_department: Department
) -> AsyncClient:
    staff = DepartmentStaff(
        department_id=other_department.id,
        first_name="Other",
        last_name="Staff",
        email="incident-endpoint-other-staff@example.com",
        password_hash=hash_password("test-password-123"),
    )
    db_session.add(staff)
    await db_session.flush()

    token = create_access_token(staff.id, Role.STAFF)
    client.headers["Authorization"] = f"Bearer {token}"
    return client


def _admin(administrator: Administrator) -> CurrentUser:
    return CurrentUser(id=administrator.id, role=Role.ADMINISTRATOR)


async def _link(
    db_session: AsyncSession,
    request_id: str,
    other_request_id: str,
    administrator: Administrator,
):
    # changed_by_administrator_id is required by ck_incident_link_history_actor
    # and must reference a real Administrator row (FK); the controller
    # derives it from current_user, so this direct-service-call test setup
    # helper must supply a real one itself.
    return await incident_linking.link_requests(
        request_id,
        other_request_id,
        db_session,
        _admin(administrator),
        changed_by_administrator_id=administrator.id,
    )


async def _make_request(
    db_session: AsyncSession,
    *,
    department: Department,
    category: RequestCategory,
    suffix: str,
) -> Request:
    req = Request(
        department_id=department.id,
        request_category_id=category.id,
        guest_name="Test Guest",
        guest_email=f"incident-endpoint-guest-{suffix}@example.com",
        description="Kaldırım kırık.",
        tracking_code=f"TRK-INCE-{suffix}",
    )
    db_session.add(req)
    await db_session.flush()
    return req


# ---------------------------------------------------------------------------
# GET /incident/ and GET /incident/{id}: role gate + department scoping
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_citizen_cannot_read_incidents(citizen_client: AsyncClient):
    response = await citizen_client.get("/incident/")
    assert response.status_code == 403
    assert response.json()["detail"] == "insufficient-role"


@pytest.mark.asyncio
async def test_unauthenticated_cannot_read_incidents(client: AsyncClient):
    response = await client.get("/incident/")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_staff_sees_only_their_own_department_incident(
    staff_client: AsyncClient,
    db_session: AsyncSession,
    department: Department,
    other_department: Department,
    category: RequestCategory,
    administrator: Administrator,
):
    own_r1 = await _make_request(
        db_session, department=department, category=category, suffix="0001"
    )
    own_r2 = await _make_request(
        db_session, department=department, category=category, suffix="0002"
    )
    own_incident = await _link(db_session, own_r1.id, own_r2.id, administrator)

    other_r1 = await _make_request(
        db_session, department=other_department, category=category, suffix="0003"
    )
    other_r2 = await _make_request(
        db_session, department=other_department, category=category, suffix="0004"
    )
    other_incident = await _link(db_session, other_r1.id, other_r2.id, administrator)

    response = await staff_client.get("/incident/")
    assert response.status_code == 200
    ids = {row["id"] for row in response.json()["incidents"]}
    assert own_incident.id in ids
    assert other_incident.id not in ids

    response = await staff_client.get(f"/incident/{other_incident.id}")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_administrator_sees_incidents_from_every_department(
    admin_client: AsyncClient,
    db_session: AsyncSession,
    department: Department,
    other_department: Department,
    category: RequestCategory,
    administrator: Administrator,
):
    # One incident per department: an incident belongs to a single department
    # (linking across two is rejected), so "sees every department" means
    # reaching both of these, where a staff member would only reach their own.
    here = await _link(
        db_session,
        (
            await _make_request(
                db_session, department=department, category=category, suffix="0005"
            )
        ).id,
        (
            await _make_request(
                db_session, department=department, category=category, suffix="0006"
            )
        ).id,
        administrator,
    )
    elsewhere = await _link(
        db_session,
        (
            await _make_request(
                db_session,
                department=other_department,
                category=category,
                suffix="0009",
            )
        ).id,
        (
            await _make_request(
                db_session,
                department=other_department,
                category=category,
                suffix="0010",
            )
        ).id,
        administrator,
    )

    for incident in (here, elsewhere):
        response = await admin_client.get(f"/incident/{incident.id}")
        assert response.status_code == 200
        assert response.json()["id"] == incident.id


# ---------------------------------------------------------------------------
# POST /request/{id}/link and /unlink
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_citizen_cannot_link_requests(
    citizen_client: AsyncClient,
    db_session: AsyncSession,
    department: Department,
    category: RequestCategory,
):
    r1 = await _make_request(
        db_session, department=department, category=category, suffix="0007"
    )
    r2 = await _make_request(
        db_session, department=department, category=category, suffix="0008"
    )

    response = await citizen_client.post(
        f"/request/{r1.id}/link", json={"other_request_id": r2.id}
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_staff_can_link_two_requests_in_their_own_department(
    staff_client: AsyncClient,
    db_session: AsyncSession,
    department: Department,
    category: RequestCategory,
):
    r1 = await _make_request(
        db_session, department=department, category=category, suffix="0009"
    )
    r2 = await _make_request(
        db_session, department=department, category=category, suffix="0010"
    )

    response = await staff_client.post(
        f"/request/{r1.id}/link", json={"other_request_id": r2.id}
    )
    assert response.status_code == 200
    assert response.json()["department_id"] == department.id


@pytest.mark.asyncio
async def test_staff_cannot_link_a_request_outside_their_department(
    staff_client: AsyncClient,
    db_session: AsyncSession,
    department: Department,
    other_department: Department,
    category: RequestCategory,
):
    own_request = await _make_request(
        db_session, department=department, category=category, suffix="0011"
    )
    foreign_request = await _make_request(
        db_session, department=other_department, category=category, suffix="0012"
    )

    response = await staff_client.post(
        f"/request/{own_request.id}/link",
        json={"other_request_id": foreign_request.id},
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_staff_cannot_unlink_a_request_outside_their_department(
    other_department_staff_client: AsyncClient,
    db_session: AsyncSession,
    department: Department,
    category: RequestCategory,
    administrator: Administrator,
):
    r1 = await _make_request(
        db_session, department=department, category=category, suffix="0013"
    )
    r2 = await _make_request(
        db_session, department=department, category=category, suffix="0014"
    )
    await _link(db_session, r1.id, r2.id, administrator)

    response = await other_department_staff_client.post(f"/request/{r1.id}/unlink")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_staff_can_unlink_a_request_in_their_own_department(
    staff_client: AsyncClient,
    db_session: AsyncSession,
    department: Department,
    category: RequestCategory,
    administrator: Administrator,
):
    r1 = await _make_request(
        db_session, department=department, category=category, suffix="0015"
    )
    r2 = await _make_request(
        db_session, department=department, category=category, suffix="0016"
    )
    await _link(db_session, r1.id, r2.id, administrator)

    response = await staff_client.post(f"/request/{r1.id}/unlink")
    assert response.status_code == 200
    assert response.json()["message"] == "request-unlinked"
