"""Tests for RequestCRUD.read_requests' `unclassified` filter and the
controller's validation of it (src/controllers/request.py,
src/crud/request.py) -- an operator's "needs manual triage" queue: requests
the hybrid classifier (or a human) never assigned a category to.
"""

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.constants.role import Role
from src.crud.request import RequestCRUD
from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.request import Request
from src.models.categories.sqlmodels.request_category import RequestCategory
from src.utils.current_user import CurrentUser


@pytest_asyncio.fixture
async def category(db_session: AsyncSession) -> RequestCategory:
    cat = RequestCategory(name="Altyapı")
    db_session.add(cat)
    await db_session.flush()
    return cat


@pytest_asyncio.fixture
async def classified_request(
    db_session: AsyncSession, category: RequestCategory
) -> Request:
    req = Request(
        guest_name="Classified Guest",
        guest_email="classified@example.com",
        description="Yol çukuru var.",
        tracking_code="TRK-UNCL-0001",
        request_category_id=category.id,
    )
    db_session.add(req)
    await db_session.flush()
    return req


@pytest_asyncio.fixture
async def unclassified_request(db_session: AsyncSession) -> Request:
    req = Request(
        guest_name="Unclassified Guest",
        guest_email="unclassified@example.com",
        description="Belirsiz bir talep.",
        tracking_code="TRK-UNCL-0002",
    )
    db_session.add(req)
    await db_session.flush()
    return req


def _admin() -> CurrentUser:
    return CurrentUser(
        id="00000000-0000-0000-0000-000000000000", role=Role.ADMINISTRATOR
    )


@pytest.mark.asyncio
async def test_unclassified_true_returns_only_requests_without_a_category(
    db_session: AsyncSession,
    classified_request: Request,
    unclassified_request: Request,
):
    result = await RequestCRUD.read_requests(
        0, 100, db_session, _admin(), unclassified=True
    )

    ids = {row.id for row in result.requests}
    assert unclassified_request.id in ids
    assert classified_request.id not in ids


@pytest.mark.asyncio
async def test_unclassified_not_given_preserves_existing_behavior(
    db_session: AsyncSession,
    classified_request: Request,
    unclassified_request: Request,
):
    result = await RequestCRUD.read_requests(0, 100, db_session, _admin())

    ids = {row.id for row in result.requests}
    assert unclassified_request.id in ids
    assert classified_request.id in ids


@pytest.mark.asyncio
async def test_unclassified_false_behaves_like_not_given(
    db_session: AsyncSession,
    classified_request: Request,
    unclassified_request: Request,
):
    result = await RequestCRUD.read_requests(
        0, 100, db_session, _admin(), unclassified=False
    )

    ids = {row.id for row in result.requests}
    assert unclassified_request.id in ids
    assert classified_request.id in ids


@pytest.mark.asyncio
async def test_unclassified_true_still_respects_other_filters(
    db_session: AsyncSession,
    unclassified_request: Request,
):
    # unclassified=True combined with a non-conflicting filter
    # (department_id) must still narrow by that filter, not just return
    # every uncategorized request regardless of department.
    other_department = Department(name="Other Department", is_active=True)
    db_session.add(other_department)
    await db_session.flush()

    other_unclassified = Request(
        guest_name="Other Guest",
        guest_email="other@example.com",
        description="Başka bir belirsiz talep.",
        tracking_code="TRK-UNCL-0003",
        department_id=other_department.id,
    )
    db_session.add(other_unclassified)
    await db_session.flush()

    result = await RequestCRUD.read_requests(
        0,
        100,
        db_session,
        _admin(),
        department_id=other_department.id,
        unclassified=True,
    )

    ids = {row.id for row in result.requests}
    assert other_unclassified.id in ids
    assert unclassified_request.id not in ids


@pytest.mark.asyncio
async def test_unclassified_true_with_request_category_id_is_rejected(
    admin_client: AsyncClient, category: RequestCategory
):
    response = await admin_client.get(
        "/request/",
        params={"unclassified": "true", "request_category_id": category.id},
    )

    assert response.status_code == 400


@pytest.mark.asyncio
async def test_unclassified_true_alone_is_accepted(
    admin_client: AsyncClient,
    classified_request: Request,
    unclassified_request: Request,
):
    response = await admin_client.get("/request/", params={"unclassified": "true"})

    assert response.status_code == 200
    ids = {row["id"] for row in response.json()["requests"]}
    assert unclassified_request.id in ids
    assert classified_request.id not in ids
