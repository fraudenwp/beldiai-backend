"""HTTP-level tests for correcting Request.request_category_id through
PATCH /request/{id}.

Before this, request_category_id correction was only ever exercised at the
CRUD layer (tests/test_request_classification_history.py, which calls
RequestCRUD.update_request directly) -- exactly the same gap
tests/test_request_spam_correction.py's own docstring already flagged and
closed for is_spam. This file closes it for request_category_id, mirroring
that file's pattern: an unauthorized caller, a wrong role, or a missing/
extra dependency at the controller boundary was never actually checked end
to end for this field either.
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
from src.models.categories.sqlmodels.request_category import RequestCategory
from src.models.categories.sqlmodels.request_classification_history import (
    RequestClassificationHistory,
)
from src.models.categories.sqlmodels.user import User
from src.utils.password import hash_password
from src.utils.token import create_access_token


@pytest_asyncio.fixture
async def citizen_client(client: AsyncClient, db_session: AsyncSession) -> AsyncClient:
    """Staff/administrator-only endpoint -- only ever used to prove a
    citizen is rejected, mirroring test_request_spam_correction.py's own.
    """
    citizen = User(
        username="category-correction-citizen",
        email="category-correction-citizen@example.com",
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
    cat = RequestCategory(name="Altyapı (HTTP testi)")
    db_session.add(cat)
    await db_session.flush()
    return cat


@pytest_asyncio.fixture
async def other_category(db_session: AsyncSession) -> RequestCategory:
    cat = RequestCategory(name="Temizlik (HTTP testi)")
    db_session.add(cat)
    await db_session.flush()
    return cat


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
        description="Yol çukuru var, kategori düzeltme testi.",
        tracking_code="TRK-CAT-0001",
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
async def test_unauthenticated_cannot_correct_request_category_id(
    client: AsyncClient, dept_request: Request, category: RequestCategory
):
    response = await client.patch(
        f"/request/{dept_request.id}", json={"request_category_id": category.id}
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "unauthenticated"


@pytest.mark.asyncio
async def test_citizen_cannot_correct_request_category_id(
    citizen_client: AsyncClient, dept_request: Request, category: RequestCategory
):
    response = await citizen_client.patch(
        f"/request/{dept_request.id}", json={"request_category_id": category.id}
    )
    assert response.status_code == 403
    assert response.json()["detail"] == "insufficient-role"


# ---------------------------------------------------------------------------
# Successful corrections, both allowed roles
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_staff_can_correct_request_category_id_and_it_is_audited(
    staff_client: AsyncClient,
    db_session: AsyncSession,
    dept_request: Request,
    category: RequestCategory,
):
    response = await staff_client.patch(
        f"/request/{dept_request.id}", json={"request_category_id": category.id}
    )
    assert response.status_code == 200
    assert response.json()["request_category_id"] == category.id

    history = await _classification_history(db_session, dept_request.id)
    assert len(history) == 1
    row = history[0]
    assert row.classifier_name == ClassifierName.OPERATOR
    assert row.predicted_category_id == category.id
    assert row.overridden_by_staff_id is not None
    assert row.overridden_by_administrator_id is None


@pytest.mark.asyncio
async def test_administrator_can_correct_request_category_id_and_it_is_audited(
    admin_client: AsyncClient,
    db_session: AsyncSession,
    dept_request: Request,
    category: RequestCategory,
):
    response = await admin_client.patch(
        f"/request/{dept_request.id}", json={"request_category_id": category.id}
    )
    assert response.status_code == 200
    assert response.json()["request_category_id"] == category.id

    history = await _classification_history(db_session, dept_request.id)
    assert len(history) == 1
    row = history[0]
    assert row.classifier_name == ClassifierName.OPERATOR
    assert row.predicted_category_id == category.id
    assert row.overridden_by_administrator_id is not None
    assert row.overridden_by_staff_id is None


@pytest.mark.asyncio
async def test_correcting_request_category_id_to_its_current_value_is_not_audited(
    admin_client: AsyncClient,
    db_session: AsyncSession,
    dept_request: Request,
    category: RequestCategory,
):
    dept_request.request_category_id = category.id
    db_session.add(dept_request)
    await db_session.flush()

    response = await admin_client.patch(
        f"/request/{dept_request.id}", json={"request_category_id": category.id}
    )
    assert response.status_code == 200

    history = await _classification_history(db_session, dept_request.id)
    assert history == []


@pytest.mark.asyncio
async def test_reassigning_request_category_id_records_a_new_override(
    admin_client: AsyncClient,
    db_session: AsyncSession,
    dept_request: Request,
    category: RequestCategory,
    other_category: RequestCategory,
):
    dept_request.request_category_id = category.id
    db_session.add(dept_request)
    await db_session.flush()

    response = await admin_client.patch(
        f"/request/{dept_request.id}", json={"request_category_id": other_category.id}
    )
    assert response.status_code == 200
    assert response.json()["request_category_id"] == other_category.id

    history = await _classification_history(db_session, dept_request.id)
    assert len(history) == 1
    assert history[0].predicted_category_id == other_category.id
