"""Linking rules that PR #40's review added: a request cannot be linked to
itself, an operator-flagged suspicious request can still be linked, and an
incident's own requests are listed through GET /request/?incident_id=.
"""

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func, select

from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.incident import Incident
from src.models.categories.sqlmodels.incident_link_history import IncidentLinkHistory
from src.models.categories.sqlmodels.request import Request
from src.models.categories.sqlmodels.request_category import RequestCategory


@pytest_asyncio.fixture
async def category(db_session: AsyncSession, department: Department) -> RequestCategory:
    row = RequestCategory(name="Altyapı", default_department_id=department.id)
    db_session.add(row)
    await db_session.flush()
    return row


async def _request(
    db_session: AsyncSession,
    category: RequestCategory,
    department: Department,
    tracking_code: str,
    **overrides,
) -> Request:
    row = Request(
        description="Yolda çukur var",
        guest_name="Test Vatandaş",
        tracking_code=tracking_code,
        request_category_id=category.id,
        department_id=department.id,
        **overrides,
    )
    db_session.add(row)
    await db_session.flush()
    return row


@pytest.mark.asyncio
async def test_a_request_cannot_be_linked_to_itself(
    admin_client: AsyncClient,
    db_session: AsyncSession,
    category: RequestCategory,
    department: Department,
):
    """Without this guard the "neither side is linked yet" branch created an
    incident holding a single request, with two identical LINKED rows."""
    request = await _request(db_session, category, department, "TRK-SELF-0001")

    response = await admin_client.post(
        f"/request/{request.id}/link", json={"other_request_id": request.id}
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "same-request"
    incidents = (
        await db_session.execute(select(func.count()).select_from(Incident))
    ).scalar()
    history = (
        await db_session.execute(select(func.count()).select_from(IncidentLinkHistory))
    ).scalar()
    assert incidents == 0
    assert history == 0


@pytest.mark.asyncio
async def test_a_suspicious_request_can_still_be_linked(
    admin_client: AsyncClient,
    db_session: AsyncSession,
    category: RequestCategory,
    department: Department,
):
    """is_suspicious is only ever set by an operator now, and grouping a
    request with its duplicates is exactly the review that flag asks for."""
    suspicious = await _request(
        db_session, category, department, "TRK-SUSP-0001", is_suspicious=True
    )
    other = await _request(db_session, category, department, "TRK-SUSP-0002")

    response = await admin_client.post(
        f"/request/{suspicious.id}/link", json={"other_request_id": other.id}
    )

    assert response.status_code == 200


@pytest.mark.asyncio
async def test_spam_requests_are_still_rejected(
    admin_client: AsyncClient,
    db_session: AsyncSession,
    category: RequestCategory,
    department: Department,
):
    spam = await _request(
        db_session, category, department, "TRK-SPAM-0001", is_spam=True
    )
    other = await _request(db_session, category, department, "TRK-SPAM-0002")

    response = await admin_client.post(
        f"/request/{spam.id}/link", json={"other_request_id": other.id}
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "request-not-linkable"


@pytest.mark.asyncio
async def test_incident_requests_are_listed_through_the_request_filter(
    admin_client: AsyncClient,
    db_session: AsyncSession,
    category: RequestCategory,
    department: Department,
):
    """The incident detail screen needs the requests grouped under it; the
    list endpoint's own filter gives it the same scoping and pagination as
    every other request list."""
    first = await _request(db_session, category, department, "TRK-LINK-0001")
    second = await _request(db_session, category, department, "TRK-LINK-0002")
    unrelated = await _request(db_session, category, department, "TRK-LINK-0003")

    link = await admin_client.post(
        f"/request/{first.id}/link", json={"other_request_id": second.id}
    )
    assert link.status_code == 200
    incident_id = link.json()["id"]

    response = await admin_client.get(f"/request/?incident_id={incident_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    listed = {row["id"] for row in body["requests"]}
    assert listed == {first.id, second.id}
    assert unrelated.id not in listed
