"""Tests for src/services/incident_linking.py (issue #35 PR 1), calling
link_requests/unlink_request directly against the session -- mirrors
tests/test_request_category_correction.py's CRUD-level style, since these
functions have no HTTP wrapping of their own to test around (that lives in
tests/test_incident_endpoints.py instead, for the authorization rules).
"""

from typing import Optional

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import select

from src.constants.incident_link_action import IncidentLinkAction
from src.constants.role import Role
from src.models.categories.sqlmodels.administrator import Administrator
from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.incident_link_history import IncidentLinkHistory
from src.models.categories.sqlmodels.request import Request
from src.models.categories.sqlmodels.request_category import RequestCategory
from src.services import incident_linking
from src.utils.current_user import CurrentUser
from src.utils.password import hash_password

_TRACKING_COUNTER = iter(range(1, 1000))


@pytest_asyncio.fixture
async def administrator(db_session: AsyncSession) -> Administrator:
    admin = Administrator(
        first_name="Test",
        last_name="Administrator",
        email="incident-linking-admin@example.com",
        password_hash=hash_password("test-password-123"),
    )
    db_session.add(admin)
    await db_session.flush()
    return admin


def _current_user(administrator: Administrator) -> CurrentUser:
    return CurrentUser(id=administrator.id, role=Role.ADMINISTRATOR)


async def _link(
    db_session: AsyncSession,
    request_id: str,
    other_request_id: str,
    administrator: Administrator,
):
    # changed_by_administrator_id is required by ck_incident_link_history_actor
    # for any non-SUGGESTED action, and must reference a real Administrator
    # row (FK) -- the controller derives it from current_user, so tests
    # calling the service directly (bypassing the controller) must supply a
    # real one themselves.
    return await incident_linking.link_requests(
        request_id,
        other_request_id,
        db_session,
        _current_user(administrator),
        changed_by_administrator_id=administrator.id,
    )


async def _unlink(
    db_session: AsyncSession, request_id: str, administrator: Administrator
) -> None:
    await incident_linking.unlink_request(
        request_id,
        db_session,
        _current_user(administrator),
        changed_by_administrator_id=administrator.id,
    )


async def _make_request(
    db_session: AsyncSession,
    *,
    department: Department,
    category: Optional[RequestCategory] = None,
    is_spam: bool = False,
    is_suspicious: bool = False,
) -> Request:
    req = Request(
        department_id=department.id,
        request_category_id=category.id if category else None,
        is_spam=is_spam,
        is_suspicious=is_suspicious,
        guest_name="Test Guest",
        guest_email=f"incident-link-guest-{next(_TRACKING_COUNTER)}@example.com",
        description="Yol çukuru büyüyor.",
        tracking_code=f"TRK-INCL-{next(_TRACKING_COUNTER):04d}",
    )
    db_session.add(req)
    await db_session.flush()
    return req


@pytest_asyncio.fixture
async def category(db_session: AsyncSession) -> RequestCategory:
    cat = RequestCategory(name="Incident Linking Test Category")
    db_session.add(cat)
    await db_session.flush()
    return cat


@pytest_asyncio.fixture
async def other_category(db_session: AsyncSession) -> RequestCategory:
    cat = RequestCategory(name="Incident Linking Other Category")
    db_session.add(cat)
    await db_session.flush()
    return cat


async def _link_history_for(db_session: AsyncSession, request_id: str):
    result = await db_session.execute(
        select(IncidentLinkHistory).where(IncidentLinkHistory.request_id == request_id)
    )
    return result.scalars().all()


# ---------------------------------------------------------------------------
# link_requests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_linking_two_independent_requests_creates_a_new_incident(
    db_session: AsyncSession,
    department: Department,
    category: RequestCategory,
    administrator: Administrator,
):
    request = await _make_request(db_session, department=department, category=category)
    other_request = await _make_request(
        db_session, department=department, category=category
    )

    incident = await _link(db_session, request.id, other_request.id, administrator)

    assert incident.request_category_id == category.id
    assert incident.department_id == department.id

    await db_session.refresh(request)
    await db_session.refresh(other_request)
    assert request.incident_id == incident.id
    assert other_request.incident_id == incident.id

    request_history = await _link_history_for(db_session, request.id)
    other_history = await _link_history_for(db_session, other_request.id)
    assert len(request_history) == 1
    assert request_history[0].action == IncidentLinkAction.LINKED
    assert len(other_history) == 1
    assert other_history[0].action == IncidentLinkAction.LINKED


@pytest.mark.asyncio
async def test_linking_a_linked_and_an_independent_request_joins_the_existing_incident(
    db_session: AsyncSession,
    department: Department,
    category: RequestCategory,
    administrator: Administrator,
):
    request = await _make_request(db_session, department=department, category=category)
    other_request = await _make_request(
        db_session, department=department, category=category
    )
    incident = await _link(db_session, request.id, other_request.id, administrator)

    third_request = await _make_request(
        db_session, department=department, category=category
    )
    result = await _link(db_session, request.id, third_request.id, administrator)

    assert result.id == incident.id
    await db_session.refresh(third_request)
    assert third_request.incident_id == incident.id

    # Exactly one new LINKED row -- for third_request only, not a second one
    # for `request` (which was already linked).
    third_history = await _link_history_for(db_session, third_request.id)
    assert len(third_history) == 1
    request_history = await _link_history_for(db_session, request.id)
    assert len(request_history) == 1


@pytest.mark.asyncio
async def test_linking_a_spam_request_is_rejected(
    db_session: AsyncSession,
    department: Department,
    category: RequestCategory,
    administrator: Administrator,
):
    spam_request = await _make_request(
        db_session, department=department, category=category, is_spam=True
    )
    other_request = await _make_request(
        db_session, department=department, category=category
    )

    with pytest.raises(HTTPException) as exc_info:
        await _link(db_session, spam_request.id, other_request.id, administrator)
    assert exc_info.value.status_code == 422


@pytest.mark.asyncio
async def test_linking_a_suspicious_request_is_allowed(
    db_session: AsyncSession,
    department: Department,
    category: RequestCategory,
    administrator: Administrator,
):
    """Unlike is_spam, is_suspicious does not block linking: nothing sets it
    automatically any more, so it only marks a request an operator wanted a
    second look at -- and grouping it with its duplicates is that look.
    """
    suspicious_request = await _make_request(
        db_session, department=department, category=category, is_suspicious=True
    )
    other_request = await _make_request(
        db_session, department=department, category=category
    )

    incident = await _link(
        db_session, suspicious_request.id, other_request.id, administrator
    )

    assert incident.id is not None


@pytest.mark.asyncio
async def test_linking_an_uncategorized_request_is_rejected(
    db_session: AsyncSession,
    department: Department,
    category: RequestCategory,
    administrator: Administrator,
):
    uncategorized_request = await _make_request(db_session, department=department)
    other_request = await _make_request(
        db_session, department=department, category=category
    )

    with pytest.raises(HTTPException) as exc_info:
        await _link(
            db_session, uncategorized_request.id, other_request.id, administrator
        )
    assert exc_info.value.status_code == 422


@pytest.mark.asyncio
async def test_linking_requests_with_different_categories_is_rejected(
    db_session: AsyncSession,
    department: Department,
    category: RequestCategory,
    other_category: RequestCategory,
    administrator: Administrator,
):
    request = await _make_request(db_session, department=department, category=category)
    other_request = await _make_request(
        db_session, department=department, category=other_category
    )

    with pytest.raises(HTTPException) as exc_info:
        await _link(db_session, request.id, other_request.id, administrator)
    assert exc_info.value.status_code == 422


@pytest.mark.asyncio
async def test_linking_two_requests_already_in_the_same_incident_is_a_noop(
    db_session: AsyncSession,
    department: Department,
    category: RequestCategory,
    administrator: Administrator,
):
    request = await _make_request(db_session, department=department, category=category)
    other_request = await _make_request(
        db_session, department=department, category=category
    )
    incident = await _link(db_session, request.id, other_request.id, administrator)

    result = await _link(db_session, request.id, other_request.id, administrator)

    assert result.id == incident.id
    # No new history rows from the no-op re-link.
    assert len(await _link_history_for(db_session, request.id)) == 1
    assert len(await _link_history_for(db_session, other_request.id)) == 1


@pytest.mark.asyncio
async def test_linking_requests_from_two_different_incidents_is_rejected(
    db_session: AsyncSession,
    department: Department,
    category: RequestCategory,
    administrator: Administrator,
):
    request_a1 = await _make_request(
        db_session, department=department, category=category
    )
    request_a2 = await _make_request(
        db_session, department=department, category=category
    )
    await _link(db_session, request_a1.id, request_a2.id, administrator)

    request_b1 = await _make_request(
        db_session, department=department, category=category
    )
    request_b2 = await _make_request(
        db_session, department=department, category=category
    )
    await _link(db_session, request_b1.id, request_b2.id, administrator)

    with pytest.raises(HTTPException) as exc_info:
        await _link(db_session, request_a1.id, request_b1.id, administrator)
    assert exc_info.value.status_code == 409


# ---------------------------------------------------------------------------
# unlink_request
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_unlinking_a_linked_request_clears_its_incident_id(
    db_session: AsyncSession,
    department: Department,
    category: RequestCategory,
    administrator: Administrator,
):
    request = await _make_request(db_session, department=department, category=category)
    other_request = await _make_request(
        db_session, department=department, category=category
    )
    await _link(db_session, request.id, other_request.id, administrator)

    await _unlink(db_session, request.id, administrator)

    await db_session.refresh(request)
    assert request.incident_id is None

    history = await _link_history_for(db_session, request.id)
    assert len(history) == 2
    assert history[-1].action == IncidentLinkAction.UNLINKED


@pytest.mark.asyncio
async def test_unlinking_a_request_with_no_incident_is_rejected(
    db_session: AsyncSession,
    department: Department,
    category: RequestCategory,
    administrator: Administrator,
):
    request = await _make_request(db_session, department=department, category=category)

    with pytest.raises(HTTPException) as exc_info:
        await _unlink(db_session, request.id, administrator)
    assert exc_info.value.status_code == 409
