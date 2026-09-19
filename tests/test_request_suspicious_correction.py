"""HTTP-level tests for correcting Request.is_suspicious through
PATCH /request/{id}, and for the request list endpoint's is_suspicious
filter.

Mirrors tests/test_request_spam_correction.py exactly, for is_suspicious
instead of is_spam (issue #20 PR 6): RequestUpdate has carried
is_suspicious since the pipeline gained the field, but PATCH /request/{id}
never audited a human correcting it (see src/crud/request.py's
update_request for the CRUD-level change and
src/models/categories/sqlmodels/request_classification_history.py's new
overridden_is_suspicious column) and no test ever exercised any of it at
the HTTP layer.
"""

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import select

from src.constants.classifier_name import ClassifierName
from src.constants.role import Role
from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.request import Request
from src.models.categories.sqlmodels.request_classification_history import (
    RequestClassificationHistory,
)
from src.models.categories.sqlmodels.user import User
from src.utils.password import hash_password
from src.utils.token import create_access_token


@pytest_asyncio.fixture
async def citizen_client(client: AsyncClient, db_session: AsyncSession) -> AsyncClient:
    """A client authenticated as a regular citizen -- PATCH /request/{id} is
    staff/administrator-only, so this is only ever used to prove a citizen
    is rejected, never to exercise the correction itself.
    """
    citizen = User(
        username="suspicious-correction-citizen",
        email="suspicious-correction-citizen@example.com",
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
async def dept_request(db_session: AsyncSession, department: Department) -> Request:
    """A request in `department` -- the same Department instance
    conftest.py's staff_client fixture scopes its staff member to, so
    staff_client can see and correct it.
    """
    req = Request(
        department_id=department.id,
        guest_name="Test Guest",
        guest_email="guest@example.com",
        description="Biraz belirsiz ama muhtemelen gercek bir sikayet.",
        tracking_code="TRK-SUSP-0001",
    )
    db_session.add(req)
    await db_session.flush()
    return req


async def _classification_history(db_session: AsyncSession, request_id: str):
    result = await db_session.execute(
        select(RequestClassificationHistory).where(
            RequestClassificationHistory.request_id == request_id
        )
    )
    return result.scalars().all()


# ---------------------------------------------------------------------------
# Authorization
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_unauthenticated_cannot_correct_is_suspicious(
    client: AsyncClient, dept_request: Request
):
    response = await client.patch(
        f"/request/{dept_request.id}", json={"is_suspicious": True}
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "unauthenticated"


@pytest.mark.asyncio
async def test_citizen_cannot_correct_is_suspicious(
    citizen_client: AsyncClient, dept_request: Request
):
    response = await citizen_client.patch(
        f"/request/{dept_request.id}", json={"is_suspicious": True}
    )
    assert response.status_code == 403
    assert response.json()["detail"] == "insufficient-role"


# ---------------------------------------------------------------------------
# Successful corrections, both allowed roles
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_staff_can_correct_is_suspicious_and_it_is_audited(
    staff_client: AsyncClient,
    db_session: AsyncSession,
    dept_request: Request,
):
    response = await staff_client.patch(
        f"/request/{dept_request.id}", json={"is_suspicious": True}
    )
    assert response.status_code == 200
    assert response.json()["is_suspicious"] is True

    history = await _classification_history(db_session, dept_request.id)
    assert len(history) == 1
    row = history[0]
    assert row.classifier_name == ClassifierName.OPERATOR
    assert row.overridden_is_suspicious is True
    assert row.predicted_category_id is None
    assert row.overridden_by_staff_id is not None
    assert row.overridden_by_administrator_id is None


@pytest.mark.asyncio
async def test_administrator_can_correct_is_suspicious_and_it_is_audited(
    admin_client: AsyncClient,
    db_session: AsyncSession,
    dept_request: Request,
):
    response = await admin_client.patch(
        f"/request/{dept_request.id}", json={"is_suspicious": True}
    )
    assert response.status_code == 200
    assert response.json()["is_suspicious"] is True

    history = await _classification_history(db_session, dept_request.id)
    assert len(history) == 1
    row = history[0]
    assert row.classifier_name == ClassifierName.OPERATOR
    assert row.overridden_is_suspicious is True
    assert row.predicted_category_id is None
    assert row.overridden_by_administrator_id is not None
    assert row.overridden_by_staff_id is None


@pytest.mark.asyncio
async def test_correcting_is_suspicious_to_its_current_value_is_not_audited(
    admin_client: AsyncClient,
    db_session: AsyncSession,
    dept_request: Request,
):
    # dept_request.is_suspicious is already False -- setting it to False
    # again is a no-op correction and must not create a history row.
    response = await admin_client.patch(
        f"/request/{dept_request.id}", json={"is_suspicious": False}
    )
    assert response.status_code == 200

    history = await _classification_history(db_session, dept_request.id)
    assert history == []


# ---------------------------------------------------------------------------
# List filter
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def suspicious_and_clean_requests(db_session: AsyncSession):
    """One request already flagged suspicious, one not -- for the
    is_suspicious filter tests below. Independent of dept_request/
    department: admin_client sees every request regardless of department,
    and the filter itself has nothing to do with department scoping.
    """
    suspicious_request = Request(
        guest_name="Suspicious Guest",
        guest_email="suspicious@example.com",
        description="Belirsiz, kismen supheli bir metin.",
        tracking_code="TRK-SUSP-LIST-0001",
        is_suspicious=True,
    )
    clean_request = Request(
        guest_name="Clean Guest",
        guest_email="clean@example.com",
        description="Yol çukuru var.",
        tracking_code="TRK-SUSP-LIST-0002",
        is_suspicious=False,
    )
    db_session.add_all([suspicious_request, clean_request])
    await db_session.flush()
    return suspicious_request, clean_request


@pytest.mark.asyncio
async def test_list_requests_filters_by_is_suspicious_true(
    admin_client: AsyncClient, suspicious_and_clean_requests
):
    suspicious_request, clean_request = suspicious_and_clean_requests

    response = await admin_client.get("/request/", params={"is_suspicious": "true"})

    assert response.status_code == 200
    ids = [row["id"] for row in response.json()["requests"]]
    assert suspicious_request.id in ids
    assert clean_request.id not in ids


@pytest.mark.asyncio
async def test_list_requests_filters_by_is_suspicious_false(
    admin_client: AsyncClient, suspicious_and_clean_requests
):
    suspicious_request, clean_request = suspicious_and_clean_requests

    response = await admin_client.get("/request/", params={"is_suspicious": "false"})

    assert response.status_code == 200
    ids = [row["id"] for row in response.json()["requests"]]
    assert clean_request.id in ids
    assert suspicious_request.id not in ids


@pytest.mark.asyncio
async def test_list_requests_without_is_suspicious_returns_both(
    admin_client: AsyncClient, suspicious_and_clean_requests
):
    suspicious_request, clean_request = suspicious_and_clean_requests

    response = await admin_client.get("/request/")

    assert response.status_code == 200
    ids = [row["id"] for row in response.json()["requests"]]
    assert suspicious_request.id in ids
    assert clean_request.id in ids
