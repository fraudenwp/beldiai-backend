"""Tests for correcting a request's priority through
PATCH /request/{id} (RequestUpdate.final_priority), at three levels:

  - HTTP, mirroring tests/test_request_spam_correction.py's own pattern --
    see that file's docstring for why HTTP, not just CRUD: the earlier
    request_category_id correction tests only ever went through
    RequestCRUD.update_request directly, never proving the controller's own
    auth/role wiring actually enforces anything.
  - CRUD, calling RequestCRUD.update_request directly -- mirrors
    tests/test_request_classification_history.py's is_spam section.
  - ck_priority_history_operator_actor, raw inserts bypassing
    RequestCRUD.update_request entirely -- mirrors that same file's
    "DB-level enforcement" section for
    ck_classification_history_operator_actor.

A staff/administrator correction is recorded on RequestPriorityHistory, not
RequestClassificationHistory -- see that table's own migration
(94e304990efa) for why it has its own overridden_final_priority/
overridden_by_* columns rather than reusing ClassifierName.OPERATOR.
"""

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import insert, select

from src.constants.role import Role
from src.crud.request import RequestCRUD
from src.models.categories.sqlmodels.administrator import Administrator
from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.department_staff import DepartmentStaff
from src.models.categories.sqlmodels.request import Request, RequestUpdate
from src.models.categories.sqlmodels.request_priority_history import (
    RequestPriorityHistory,
)
from src.models.categories.sqlmodels.user import User
from src.utils.current_user import CurrentUser
from src.utils.password import hash_password
from src.utils.token import create_access_token


@pytest_asyncio.fixture
async def citizen_client(client: AsyncClient, db_session: AsyncSession) -> AsyncClient:
    """A client authenticated as a regular citizen -- PATCH /request/{id} is
    staff/administrator-only, so this is only ever used to prove a citizen
    is rejected, never to exercise the correction itself.
    """
    citizen = User(
        username="priority-correction-citizen",
        email="priority-correction-citizen@example.com",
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
    """A request in `department`, already scored at level 4 (priority_score
    80.0) -- the same Department instance conftest.py's staff_client fixture
    scopes its staff member to, so staff_client can see and correct it.
    """
    req = Request(
        department_id=department.id,
        guest_name="Test Guest",
        guest_email="guest@example.com",
        description="Yol çukuru büyüyor, acil bakım gerekiyor.",
        tracking_code="TRK-PRIORITY-0001",
        priority_score=80.0,
    )
    db_session.add(req)
    await db_session.flush()
    return req


@pytest_asyncio.fixture
async def unscored_dept_request(
    db_session: AsyncSession, department: Department
) -> Request:
    """A request the pipeline never scored -- priority_score is still its
    schema default (50.0), not a multiple of _PRIORITY_SCALE. Exists to
    prove the no-op check compares priority_score values directly rather
    than round-tripping through a level (see RequestCRUD.update_request's
    comment on why: round(50.0 / 20) collides with level 2).
    """
    req = Request(
        department_id=department.id,
        guest_name="Test Guest",
        guest_email="guest@example.com",
        description="Henüz sınıflandırılmamış bir talep.",
        tracking_code="TRK-PRIORITY-0002",
    )
    db_session.add(req)
    await db_session.flush()
    return req


async def _priority_history(db_session: AsyncSession, request_id: str):
    result = await db_session.execute(
        select(RequestPriorityHistory).where(
            RequestPriorityHistory.request_id == request_id
        )
    )
    return result.scalars().all()


# ---------------------------------------------------------------------------
# Authorization
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_unauthenticated_cannot_correct_priority(
    client: AsyncClient, dept_request: Request
):
    response = await client.patch(
        f"/request/{dept_request.id}", json={"final_priority": 5}
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "unauthenticated"


@pytest.mark.asyncio
async def test_citizen_cannot_correct_priority(
    citizen_client: AsyncClient, dept_request: Request
):
    response = await citizen_client.patch(
        f"/request/{dept_request.id}", json={"final_priority": 5}
    )
    assert response.status_code == 403
    assert response.json()["detail"] == "insufficient-role"


# ---------------------------------------------------------------------------
# Successful corrections, both allowed roles
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_staff_can_correct_priority_and_it_is_audited(
    staff_client: AsyncClient,
    db_session: AsyncSession,
    dept_request: Request,
):
    response = await staff_client.patch(
        f"/request/{dept_request.id}", json={"final_priority": 5}
    )
    assert response.status_code == 200
    assert response.json()["priority_score"] == pytest.approx(100.0)

    history = await _priority_history(db_session, dept_request.id)
    assert len(history) == 1
    row = history[0]
    assert row.overridden_final_priority == 5
    assert row.final_priority == 5
    assert row.overridden_by_staff_id is not None
    assert row.overridden_by_administrator_id is None
    # No model baseline for a manual correction -- see
    # ck_priority_history_operator_actor.
    assert row.base_priority is None
    assert row.predicted_urgency is None
    assert row.confidence is None


@pytest.mark.asyncio
async def test_administrator_can_correct_priority_and_it_is_audited(
    admin_client: AsyncClient,
    db_session: AsyncSession,
    dept_request: Request,
):
    response = await admin_client.patch(
        f"/request/{dept_request.id}", json={"final_priority": 2}
    )
    assert response.status_code == 200
    assert response.json()["priority_score"] == pytest.approx(40.0)

    history = await _priority_history(db_session, dept_request.id)
    assert len(history) == 1
    row = history[0]
    assert row.overridden_final_priority == 2
    assert row.final_priority == 2
    assert row.overridden_by_administrator_id is not None
    assert row.overridden_by_staff_id is None
    assert row.base_priority is None
    assert row.predicted_urgency is None
    assert row.confidence is None


@pytest.mark.asyncio
async def test_administrator_can_correct_priority_to_level_one(
    admin_client: AsyncClient,
    db_session: AsyncSession,
    dept_request: Request,
):
    # Level 1 (priority_score=20) is unreachable through the automated
    # pipeline today (the urgency classifier's own label floor is "2"), but
    # is a real point on RequestUpdate.final_priority's 1-5 domain -- an
    # operator's own judgment is not bound by what the model can predict.
    response = await admin_client.patch(
        f"/request/{dept_request.id}", json={"final_priority": 1}
    )
    assert response.status_code == 200
    assert response.json()["priority_score"] == pytest.approx(20.0)

    history = await _priority_history(db_session, dept_request.id)
    assert len(history) == 1
    assert history[0].overridden_final_priority == 1


# ---------------------------------------------------------------------------
# No-op
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_correcting_priority_to_its_current_value_is_not_audited(
    admin_client: AsyncClient,
    db_session: AsyncSession,
    dept_request: Request,
):
    # dept_request is already at level 4 (priority_score=80.0) -- setting it
    # to 4 again is a no-op correction. It still returns 200 and still
    # writes Request.priority_score (harmless, same value -- matching
    # is_spam/request_category_id's own generic-update-always-runs
    # behavior), but must not create a RequestPriorityHistory row.
    response = await admin_client.patch(
        f"/request/{dept_request.id}", json={"final_priority": 4}
    )
    assert response.status_code == 200
    assert response.json()["priority_score"] == pytest.approx(80.0)

    history = await _priority_history(db_session, dept_request.id)
    assert history == []


@pytest.mark.asyncio
async def test_correcting_an_unscored_request_to_level_two_is_audited(
    admin_client: AsyncClient,
    db_session: AsyncSession,
    unscored_dept_request: Request,
):
    # unscored_dept_request.priority_score is 50.0 (schema default, never
    # scored by the pipeline) -- not a multiple of 20. A naive
    # round(50.0 / 20) == 2 would wrongly treat a first-time correction to
    # level 2 as "unchanged". This is the regression test for that: it must
    # be audited, since the request's priority genuinely changed (50.0 ->
    # 40.0), not silently skipped.
    response = await admin_client.patch(
        f"/request/{unscored_dept_request.id}", json={"final_priority": 2}
    )
    assert response.status_code == 200
    assert response.json()["priority_score"] == pytest.approx(40.0)

    history = await _priority_history(db_session, unscored_dept_request.id)
    assert len(history) == 1
    assert history[0].overridden_final_priority == 2


# ---------------------------------------------------------------------------
# CRUD-level: RequestCRUD.update_request directly
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def administrator(db_session: AsyncSession) -> Administrator:
    admin = Administrator(
        first_name="Test",
        last_name="Administrator",
        email="priority-correction-admin@example.com",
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
        email="priority-correction-staff@example.com",
        password_hash=hash_password("test-password-123"),
    )
    db_session.add(staff)
    await db_session.flush()
    return staff


@pytest.mark.asyncio
async def test_update_request_records_operator_override_when_final_priority_changes(
    db_session: AsyncSession,
    dept_request: Request,
    administrator: Administrator,
):
    admin = CurrentUser(id=administrator.id, role=Role.ADMINISTRATOR)

    await RequestCRUD.update_request(
        dept_request.id,
        RequestUpdate(final_priority=5),
        db_session,
        admin,
        changed_by_administrator_id=admin.id,
    )

    result = await db_session.execute(
        select(RequestPriorityHistory).where(
            RequestPriorityHistory.request_id == dept_request.id
        )
    )
    rows = result.scalars().all()
    assert len(rows) == 1
    assert rows[0].overridden_final_priority == 5
    assert rows[0].final_priority == 5
    assert rows[0].overridden_by_administrator_id == admin.id
    assert rows[0].overridden_by_staff_id is None
    assert rows[0].base_priority is None


@pytest.mark.asyncio
async def test_update_request_does_not_record_when_final_priority_unchanged(
    db_session: AsyncSession,
    dept_request: Request,
    administrator: Administrator,
):
    admin = CurrentUser(id=administrator.id, role=Role.ADMINISTRATOR)
    # dept_request is already at level 4 (priority_score=80.0) -- setting it
    # to 4 again must not log a no-op correction.
    await RequestCRUD.update_request(
        dept_request.id,
        RequestUpdate(final_priority=4),
        db_session,
        admin,
        changed_by_administrator_id=admin.id,
    )

    result = await db_session.execute(
        select(RequestPriorityHistory).where(
            RequestPriorityHistory.request_id == dept_request.id
        )
    )
    assert result.scalars().all() == []


@pytest.mark.asyncio
async def test_update_request_does_not_record_priority_when_category_changes(
    db_session: AsyncSession,
    dept_request: Request,
    administrator: Administrator,
):
    # An unrelated field update (a category correction has its own audit
    # trail on RequestClassificationHistory) must not create a
    # RequestPriorityHistory row -- final_priority was never in this
    # payload.
    admin = CurrentUser(id=administrator.id, role=Role.ADMINISTRATOR)

    await RequestCRUD.update_request(
        dept_request.id,
        RequestUpdate(resolution_description="Ekip yönlendirildi."),
        db_session,
        admin,
        changed_by_administrator_id=admin.id,
    )

    result = await db_session.execute(
        select(RequestPriorityHistory).where(
            RequestPriorityHistory.request_id == dept_request.id
        )
    )
    assert result.scalars().all() == []


# ---------------------------------------------------------------------------
# ck_priority_history_operator_actor: DB-level enforcement
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_operator_row_with_no_actor_is_rejected_by_db(
    db_session: AsyncSession, dept_request: Request
):
    with pytest.raises(IntegrityError):
        await db_session.execute(
            insert(RequestPriorityHistory).values(
                request_id=dept_request.id,
                final_priority=5,
                overridden_final_priority=5,
            )
        )


@pytest.mark.asyncio
async def test_operator_row_with_both_actors_is_rejected_by_db(
    db_session: AsyncSession,
    dept_request: Request,
    administrator: Administrator,
    department_staff: DepartmentStaff,
):
    with pytest.raises(IntegrityError):
        await db_session.execute(
            insert(RequestPriorityHistory).values(
                request_id=dept_request.id,
                final_priority=5,
                overridden_final_priority=5,
                overridden_by_staff_id=department_staff.id,
                overridden_by_administrator_id=administrator.id,
            )
        )


@pytest.mark.asyncio
async def test_operator_row_with_a_base_priority_is_rejected_by_db(
    db_session: AsyncSession, dept_request: Request, administrator: Administrator
):
    # An operator row must not carry a model-attempt field either --
    # base_priority is meaningless for a manual correction (see the model
    # docstring), and the CHECK constraint rejects a row that tries to be
    # both shapes at once.
    with pytest.raises(IntegrityError):
        await db_session.execute(
            insert(RequestPriorityHistory).values(
                request_id=dept_request.id,
                base_priority=4,
                final_priority=5,
                overridden_final_priority=5,
                overridden_by_administrator_id=administrator.id,
            )
        )


@pytest.mark.asyncio
async def test_model_row_with_an_actor_is_rejected_by_db(
    db_session: AsyncSession, dept_request: Request, administrator: Administrator
):
    # The mirror image of the previous test: a model-shaped row (real
    # base_priority, no override) must not name an actor either.
    with pytest.raises(IntegrityError):
        await db_session.execute(
            insert(RequestPriorityHistory).values(
                request_id=dept_request.id,
                base_priority=4,
                final_priority=4,
                overridden_by_administrator_id=administrator.id,
            )
        )


@pytest.mark.asyncio
async def test_model_row_without_base_priority_is_rejected_by_db(
    db_session: AsyncSession, dept_request: Request
):
    # A row naming no override and no actor is only legal if it still has a
    # real base_priority -- otherwise it is neither a model attempt nor an
    # operator correction, just an empty fact.
    with pytest.raises(IntegrityError):
        await db_session.execute(
            insert(RequestPriorityHistory).values(
                request_id=dept_request.id,
                final_priority=4,
            )
        )


@pytest.mark.asyncio
async def test_operator_row_with_one_actor_and_no_model_fields_is_accepted_by_db(
    db_session: AsyncSession, dept_request: Request, administrator: Administrator
):
    result = await db_session.execute(
        insert(RequestPriorityHistory)
        .values(
            request_id=dept_request.id,
            final_priority=5,
            overridden_final_priority=5,
            overridden_by_administrator_id=administrator.id,
        )
        .returning(RequestPriorityHistory)
    )
    row = result.scalars().one()
    assert row.overridden_final_priority == 5
    assert row.base_priority is None
