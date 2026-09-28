"""DB-level enforcement of ck_incident_link_history_actor (issue #35 PR 1) --
mirrors tests/test_request_priority_correction.py's own
"ck_priority_history_operator_actor: DB-level enforcement" section: raw
inserts bypassing src/services/incident_linking.py entirely, proving the
CHECK constraint itself rejects an illegal row shape regardless of what any
Python-level caller does.

Two legal shapes:
  - action = 'SUGGESTED' (PR 2's automatic candidate detection, not written
    by this PR): no actor at all -- a model's output, nobody's action.
  - action != 'SUGGESTED' (LINKED/REJECTED/UNLINKED, always a human's
    decision here): exactly one of changed_by_staff_id/
    changed_by_administrator_id.
"""

import pytest
import pytest_asyncio
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import insert

from src.constants.incident_link_action import IncidentLinkAction
from src.models.categories.sqlmodels.administrator import Administrator
from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.department_staff import DepartmentStaff
from src.models.categories.sqlmodels.incident import Incident
from src.models.categories.sqlmodels.incident_link_history import IncidentLinkHistory
from src.models.categories.sqlmodels.request import Request
from src.models.categories.sqlmodels.request_category import RequestCategory
from src.utils.password import hash_password


@pytest_asyncio.fixture
async def category(db_session: AsyncSession) -> RequestCategory:
    cat = RequestCategory(name="Incident Model Test Category")
    db_session.add(cat)
    await db_session.flush()
    return cat


@pytest_asyncio.fixture
async def incident(
    db_session: AsyncSession, department: Department, category: RequestCategory
) -> Incident:
    inc = Incident(request_category_id=category.id, department_id=department.id)
    db_session.add(inc)
    await db_session.flush()
    return inc


@pytest_asyncio.fixture
async def linked_request(
    db_session: AsyncSession,
    department: Department,
    category: RequestCategory,
    incident: Incident,
) -> Request:
    req = Request(
        department_id=department.id,
        request_category_id=category.id,
        incident_id=incident.id,
        guest_name="Test Guest",
        guest_email="incident-model-guest@example.com",
        description="Su borusu patladı.",
        tracking_code="TRK-INCM-0001",
    )
    db_session.add(req)
    await db_session.flush()
    return req


@pytest_asyncio.fixture
async def administrator(db_session: AsyncSession) -> Administrator:
    admin = Administrator(
        first_name="Test",
        last_name="Administrator",
        email="incident-model-admin@example.com",
        password_hash=hash_password("test-password-123"),
    )
    db_session.add(admin)
    await db_session.flush()
    return admin


@pytest_asyncio.fixture
async def department_staff(
    db_session: AsyncSession, department: Department
) -> DepartmentStaff:
    staff = DepartmentStaff(
        department_id=department.id,
        first_name="Test",
        last_name="Staff",
        email="incident-model-staff@example.com",
        password_hash=hash_password("test-password-123"),
    )
    db_session.add(staff)
    await db_session.flush()
    return staff


@pytest.mark.asyncio
async def test_suggested_with_no_actor_is_accepted_by_db(
    db_session: AsyncSession, incident: Incident, linked_request: Request
):
    result = await db_session.execute(
        insert(IncidentLinkHistory)
        .values(
            incident_id=incident.id,
            request_id=linked_request.id,
            action=IncidentLinkAction.SUGGESTED,
        )
        .returning(IncidentLinkHistory)
    )
    row = result.scalars().one()
    assert row.changed_by_staff_id is None
    assert row.changed_by_administrator_id is None


@pytest.mark.asyncio
async def test_suggested_with_an_actor_is_rejected_by_db(
    db_session: AsyncSession,
    incident: Incident,
    linked_request: Request,
    department_staff: DepartmentStaff,
):
    with pytest.raises(IntegrityError):
        await db_session.execute(
            insert(IncidentLinkHistory).values(
                incident_id=incident.id,
                request_id=linked_request.id,
                action=IncidentLinkAction.SUGGESTED,
                changed_by_staff_id=department_staff.id,
            )
        )


@pytest.mark.asyncio
async def test_linked_with_no_actor_is_rejected_by_db(
    db_session: AsyncSession, incident: Incident, linked_request: Request
):
    with pytest.raises(IntegrityError):
        await db_session.execute(
            insert(IncidentLinkHistory).values(
                incident_id=incident.id,
                request_id=linked_request.id,
                action=IncidentLinkAction.LINKED,
            )
        )


@pytest.mark.asyncio
async def test_linked_with_both_actors_is_rejected_by_db(
    db_session: AsyncSession,
    incident: Incident,
    linked_request: Request,
    administrator: Administrator,
    department_staff: DepartmentStaff,
):
    with pytest.raises(IntegrityError):
        await db_session.execute(
            insert(IncidentLinkHistory).values(
                incident_id=incident.id,
                request_id=linked_request.id,
                action=IncidentLinkAction.LINKED,
                changed_by_staff_id=department_staff.id,
                changed_by_administrator_id=administrator.id,
            )
        )


@pytest.mark.asyncio
async def test_linked_with_exactly_one_actor_is_accepted_by_db(
    db_session: AsyncSession,
    incident: Incident,
    linked_request: Request,
    department_staff: DepartmentStaff,
):
    result = await db_session.execute(
        insert(IncidentLinkHistory)
        .values(
            incident_id=incident.id,
            request_id=linked_request.id,
            action=IncidentLinkAction.LINKED,
            changed_by_staff_id=department_staff.id,
        )
        .returning(IncidentLinkHistory)
    )
    row = result.scalars().one()
    assert row.changed_by_staff_id == department_staff.id
    assert row.changed_by_administrator_id is None


@pytest.mark.asyncio
async def test_unlinked_with_exactly_one_actor_is_accepted_by_db(
    db_session: AsyncSession,
    incident: Incident,
    linked_request: Request,
    administrator: Administrator,
):
    result = await db_session.execute(
        insert(IncidentLinkHistory)
        .values(
            incident_id=incident.id,
            request_id=linked_request.id,
            action=IncidentLinkAction.UNLINKED,
            changed_by_administrator_id=administrator.id,
        )
        .returning(IncidentLinkHistory)
    )
    row = result.scalars().one()
    assert row.changed_by_administrator_id == administrator.id
    assert row.changed_by_staff_id is None


@pytest.mark.asyncio
async def test_rejected_with_no_actor_is_rejected_by_db(
    db_session: AsyncSession, incident: Incident, linked_request: Request
):
    with pytest.raises(IntegrityError):
        await db_session.execute(
            insert(IncidentLinkHistory).values(
                incident_id=incident.id,
                request_id=linked_request.id,
                action=IncidentLinkAction.REJECTED,
            )
        )
