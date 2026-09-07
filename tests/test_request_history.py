"""Comprehensive tests for request history (audit logs) endpoints."""

from collections.abc import AsyncGenerator
from typing import Tuple

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.constants.resolution_status import ResolutionStatus
from src.constants.review_status import ReviewStatus
from src.constants.role import Role
from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.department_staff import DepartmentStaff
from src.models.categories.sqlmodels.request import Request
from src.models.categories.sqlmodels.request_department_assignment_history import (
    RequestDepartmentAssignmentHistory,
)
from src.models.categories.sqlmodels.user import User
from src.utils.password import hash_password
from src.utils.token import create_access_token


@pytest_asyncio.fixture
async def departments(
    db_session: AsyncSession,
) -> Tuple[Department, Department]:
    """Create two separate departments for isolation tests."""
    dept1 = Department(name="Fen İşleri", is_active=True)
    dept2 = Department(name="Park ve Bahçeler", is_active=True)
    db_session.add_all([dept1, dept2])
    await db_session.flush()
    return dept1, dept2


@pytest_asyncio.fixture
async def staff_client(
    client: AsyncClient,
    db_session: AsyncSession,
    departments: Tuple[Department, Department],
) -> AsyncClient:
    """A client authenticated as staff belonging to Department 1."""
    dept1, _ = departments
    staff = DepartmentStaff(
        department_id=dept1.id,
        first_name="Ali",
        last_name="Personel",
        email="ali.personel@example.com",
        password_hash=hash_password("staff-secret-1"),
        is_active=True,
    )
    db_session.add(staff)
    await db_session.flush()

    token = create_access_token(staff.id, Role.STAFF)
    client.headers["Authorization"] = f"Bearer {token}"
    return client


@pytest_asyncio.fixture
async def other_staff_client(
    db_session: AsyncSession,
    departments: Tuple[Department, Department],
) -> AsyncGenerator[AsyncClient, None]:
    """A client authenticated as staff belonging to Department 2 (isolated department)."""
    from httpx import ASGITransport

    from src.database import get_session
    from src.main import app

    _, dept2 = departments
    staff2 = DepartmentStaff(
        department_id=dept2.id,
        first_name="Veli",
        last_name="Personel",
        email="veli.personel@example.com",
        password_hash=hash_password("staff-secret-2"),
        is_active=True,
    )
    db_session.add(staff2)
    await db_session.flush()

    token = create_access_token(staff2.id, Role.STAFF)

    async def _override_get_session():
        yield db_session

    app.dependency_overrides[get_session] = _override_get_session
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://test",
        headers={"Authorization": f"Bearer {token}"},
    ) as ac:
        yield ac


@pytest_asyncio.fixture
async def citizen_client(
    client: AsyncClient,
    db_session: AsyncSession,
) -> AsyncClient:
    """A client authenticated as a regular citizen."""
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
    return client


@pytest_asyncio.fixture
async def dept1_request(
    db_session: AsyncSession,
    departments: Tuple[Department, Department],
) -> Request:
    """Create a sample request assigned to Department 1."""
    dept1, _ = departments
    req = Request(
        department_id=dept1.id,
        description="Yol çukuru şikayeti",
        guest_name="Ahmet Vatandaş",
        guest_email="ahmet@example.com",
        tracking_code="TRK-FEN-0001",
        review_status=ReviewStatus.PENDING,
        resolution_status=ResolutionStatus.ONGOING,
    )
    db_session.add(req)
    await db_session.flush()
    return req


# ---------------------------------------------------------------------------
# 1. Authorization Tests (Unauthorized, Citizen, Forbidden)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_history_endpoints_unauthenticated(
    client: AsyncClient,
    dept1_request: Request,
):
    """Anonymous requests must be rejected with 401 Unauthorized."""
    endpoints = [
        f"/request/{dept1_request.id}/history/review/",
        f"/request/{dept1_request.id}/history/resolution/",
        f"/request/{dept1_request.id}/history/assignment/",
        f"/request/{dept1_request.id}/history/",
    ]
    for url in endpoints:
        response = await client.get(url)
        assert response.status_code == 401
        assert response.json()["detail"] == "unauthenticated"


@pytest.mark.asyncio
async def test_history_endpoints_forbidden_for_citizen(
    citizen_client: AsyncClient,
    dept1_request: Request,
):
    """Citizens cannot access audit history; must return 403 Forbidden."""
    endpoints = [
        f"/request/{dept1_request.id}/history/review/",
        f"/request/{dept1_request.id}/history/resolution/",
        f"/request/{dept1_request.id}/history/assignment/",
        f"/request/{dept1_request.id}/history/",
    ]
    for url in endpoints:
        response = await citizen_client.get(url)
        assert response.status_code == 403
        assert response.json()["detail"] == "insufficient-role"


# ---------------------------------------------------------------------------
# 2. Empty Result & Non-Existent Request Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_history_empty_result_returns_200_with_empty_list(
    admin_client: AsyncClient,
    dept1_request: Request,
):
    """A valid request with no transitions yet must return 200 OK with empty list, not 404."""
    review_res = await admin_client.get(f"/request/{dept1_request.id}/history/review/")
    assert review_res.status_code == 200
    review_data = review_res.json()
    assert review_data["total"] == 0
    assert review_data["histories"] == []

    resolution_res = await admin_client.get(
        f"/request/{dept1_request.id}/history/resolution/"
    )
    assert resolution_res.status_code == 200
    resolution_data = resolution_res.json()
    assert resolution_data["total"] == 0
    assert resolution_data["histories"] == []

    assignment_res = await admin_client.get(
        f"/request/{dept1_request.id}/history/assignment/"
    )
    assert assignment_res.status_code == 200
    assignment_data = assignment_res.json()
    assert assignment_data["total"] == 0
    assert assignment_data["histories"] == []

    combined_res = await admin_client.get(f"/request/{dept1_request.id}/history/")
    assert combined_res.status_code == 200
    combined_data = combined_res.json()
    assert combined_data["review_status_histories"] == []
    assert combined_data["resolution_status_histories"] == []
    assert combined_data["department_assignment_histories"] == []


@pytest.mark.asyncio
async def test_history_non_existent_request_returns_404(
    admin_client: AsyncClient,
):
    """A non-existent request ID must return 404 request-not-found."""
    fake_id = "018f0000-0000-7000-8000-000000000000"
    endpoints = [
        f"/request/{fake_id}/history/review/",
        f"/request/{fake_id}/history/resolution/",
        f"/request/{fake_id}/history/assignment/",
        f"/request/{fake_id}/history/",
    ]
    for url in endpoints:
        response = await admin_client.get(url)
        assert response.status_code == 404
        assert response.json()["detail"] == "request-not-found"


# ---------------------------------------------------------------------------
# 3. Department Isolation & Information Leakage Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_staff_cannot_see_other_department_history(
    other_staff_client: AsyncClient,
    dept1_request: Request,
):
    """Staff of Department 2 querying a Department 1 request must receive 404 without leaking existence."""
    endpoints = [
        f"/request/{dept1_request.id}/history/review/",
        f"/request/{dept1_request.id}/history/resolution/",
        f"/request/{dept1_request.id}/history/assignment/",
        f"/request/{dept1_request.id}/history/",
    ]
    for url in endpoints:
        response = await other_staff_client.get(url)
        assert response.status_code == 404
        assert response.json()["detail"] == "request-not-found"


@pytest.mark.asyncio
async def test_staff_can_see_own_department_history(
    staff_client: AsyncClient,
    dept1_request: Request,
):
    """Staff of Department 1 querying their own department's request must receive 200 OK."""
    response = await staff_client.get(f"/request/{dept1_request.id}/history/review/")
    assert response.status_code == 200
    assert response.json()["total"] == 0


# ---------------------------------------------------------------------------
# 4. Status Update Logs History & Deduplication Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_status_update_logs_history_and_same_value_does_not_duplicate(
    admin_client: AsyncClient,
    dept1_request: Request,
):
    """Updating review_status creates a history row. Re-updating with the same value does not create another row."""
    # 1. Update review_status: PENDING -> APPROVED
    patch1 = await admin_client.patch(
        f"/request/{dept1_request.id}",
        json={"review_status": ReviewStatus.APPROVED.value},
    )
    assert patch1.status_code == 200

    # Check history: should have 1 record
    res1 = await admin_client.get(f"/request/{dept1_request.id}/history/review/")
    assert res1.status_code == 200
    data1 = res1.json()
    assert data1["total"] == 1
    assert data1["histories"][0]["status"] == ReviewStatus.APPROVED

    # 2. Update with the SAME review_status again: APPROVED -> APPROVED
    patch2 = await admin_client.patch(
        f"/request/{dept1_request.id}",
        json={"review_status": ReviewStatus.APPROVED.value},
    )
    assert patch2.status_code == 200

    # Check history again: should STILL have only 1 record (no duplicate row)
    res2 = await admin_client.get(f"/request/{dept1_request.id}/history/review/")
    assert res2.status_code == 200
    data2 = res2.json()
    assert data2["total"] == 1

    # 3. Update review_status to another value: APPROVED -> REJECTED
    patch3 = await admin_client.patch(
        f"/request/{dept1_request.id}",
        json={"review_status": ReviewStatus.REJECTED.value},
    )
    assert patch3.status_code == 200

    # Check history: should now have 2 records in chronological order
    res3 = await admin_client.get(f"/request/{dept1_request.id}/history/review/")
    assert res3.status_code == 200
    data3 = res3.json()
    assert data3["total"] == 2
    assert data3["histories"][0]["status"] == ReviewStatus.APPROVED
    assert data3["histories"][1]["status"] == ReviewStatus.REJECTED


# ---------------------------------------------------------------------------
# 5. Combined History & Assignment History Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_combined_history_and_assignment(
    admin_client: AsyncClient,
    db_session: AsyncSession,
    dept1_request: Request,
    departments: Tuple[Department, Department],
):
    """Test resolution status updates, department assignment history rows, and combined history endpoint."""
    _, dept2 = departments

    # Add resolution transition
    patch_res = await admin_client.patch(
        f"/request/{dept1_request.id}",
        json={"resolution_status": ResolutionStatus.RESOLVED.value},
    )
    assert patch_res.status_code == 200

    # Insert a department assignment history row directly
    assignment = RequestDepartmentAssignmentHistory(
        request_id=dept1_request.id,
        department_id=dept2.id,
    )
    db_session.add(assignment)
    await db_session.flush()

    # Query individual assignment history
    assign_res = await admin_client.get(
        f"/request/{dept1_request.id}/history/assignment/"
    )
    assert assign_res.status_code == 200
    assign_data = assign_res.json()
    assert assign_data["total"] == 1
    assert assign_data["histories"][0]["department_id"] == dept2.id

    # Query combined history
    comb_res = await admin_client.get(f"/request/{dept1_request.id}/history/")
    assert comb_res.status_code == 200
    comb_data = comb_res.json()
    assert len(comb_data["resolution_status_histories"]) == 1
    assert (
        comb_data["resolution_status_histories"][0]["status"]
        == ResolutionStatus.RESOLVED
    )
    assert len(comb_data["department_assignment_histories"]) == 1
    assert comb_data["department_assignment_histories"][0]["department_id"] == dept2.id


# ---------------------------------------------------------------------------
# 6. Pagination Validation Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_history_pagination_validation(
    admin_client: AsyncClient,
    dept1_request: Request,
):
    """Invalid skip or limit must return 422 Unprocessable Entity."""
    invalid_skip = await admin_client.get(
        f"/request/{dept1_request.id}/history/review/?skip=-1&limit=10"
    )
    assert invalid_skip.status_code == 422

    invalid_limit_zero = await admin_client.get(
        f"/request/{dept1_request.id}/history/review/?skip=0&limit=0"
    )
    assert invalid_limit_zero.status_code == 422

    invalid_limit_huge = await admin_client.get(
        f"/request/{dept1_request.id}/history/review/?skip=0&limit=1001"
    )
    assert invalid_limit_huge.status_code == 422
