"""Tests for SLA definition, calculation engine, and policy management."""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.constants.notification_event_type import NotificationEventType
from src.constants.notification_status import NotificationStatus
from src.constants.resolution_status import ResolutionStatus
from src.constants.role import Role
from src.constants.sla_status import SlaStatus
from src.crud.request_notification import RequestNotificationCRUD
from src.crud.sla_policy import SlaPolicyCRUD
from src.models.categories.basemodels.for_sqlmodels.sla_policy import (
    SlaPolicyResponse,
)
from src.models.categories.sqlmodels.administrator import Administrator
from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.department_staff import DepartmentStaff
from src.models.categories.sqlmodels.request import Request
from src.models.categories.sqlmodels.request_category import RequestCategory
from src.models.categories.sqlmodels.sla_policy import (
    SlaPolicy,
    SlaPolicyCreate,
    SlaPolicyUpdate,
)
from src.models.categories.sqlmodels.user import User
from src.services.email import EmailService
from src.services.sla import SlaService
from src.tasks.categories.request import (
    cron_check_sla_violations,
)
from src.utils.password import hash_password
from src.utils.token import create_access_token


def _utc_dt(year=2026, month=9, day=15, hour=12, minute=0, second=0) -> datetime:
    return datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc)


# ==============================================================================
# 1. Pure Calculation Unit Tests (Edge Cases, Boundaries, Freezing)
# ==============================================================================


def test_sla_calculation_no_policy():
    """A request with no matching policy must explicitly return NO_POLICY."""
    created_at = _utc_dt(hour=10)
    req = Request(
        id="req-1",
        created_at=created_at,
        description="No policy request",
        tracking_code="TRK-001",
    )

    result = SlaService.calculate_sla(
        request=req,
        policy=None,
        as_of=_utc_dt(hour=15),
    )

    assert result is not None
    assert result.status == SlaStatus.NO_POLICY
    assert result.target_hours is None
    assert result.deadline is None
    assert result.remaining_seconds is None
    assert result.breached_by_seconds is None
    assert result.elapsed_seconds == 5 * 3600


def test_sla_calculation_boundary_conditions():
    """Boundary testing:

    - 1 second before warning threshold: COMPLIANT
    - exactly at warning threshold (80%): APPROACHING
    - 1 second before deadline: APPROACHING
    - exactly at deadline: BREACHED
    - 1 second after deadline: BREACHED (breached_by_seconds = 1)
    """
    created_at = _utc_dt(hour=0, minute=0, second=0)
    req = Request(
        id="req-boundary",
        created_at=created_at,
        description="Boundary test request",
        tracking_code="TRK-BOUND",
    )
    # Policy: 10 hours target, 80% warning threshold (8 hours = 28800s)
    # Target seconds = 36000s
    policy = SlaPolicyResponse(
        id="pol-1",
        name="10-hour policy",
        target_hours=10,
        warning_threshold_percentage=80,
        is_active=True,
        created_at=_utc_dt(),
    )

    # 1 second before warning threshold (7 hours, 59 min, 59 sec = 28799s)
    res_compliant = SlaService.calculate_sla(
        request=req,
        policy=policy,
        as_of=created_at + timedelta(seconds=28799),
    )
    assert res_compliant.status == SlaStatus.COMPLIANT
    assert res_compliant.elapsed_seconds == 28799
    assert res_compliant.remaining_seconds == 36000 - 28799
    assert res_compliant.breached_by_seconds == 0

    # Exactly at warning threshold (8 hours = 28800s)
    res_approaching = SlaService.calculate_sla(
        request=req,
        policy=policy,
        as_of=created_at + timedelta(seconds=28800),
    )
    assert res_approaching.status == SlaStatus.APPROACHING
    assert res_approaching.elapsed_seconds == 28800
    assert res_approaching.remaining_seconds == 36000 - 28800
    assert res_approaching.breached_by_seconds == 0

    # 1 second before deadline (9 hours, 59 min, 59 sec = 35999s)
    res_one_sec_before = SlaService.calculate_sla(
        request=req,
        policy=policy,
        as_of=created_at + timedelta(seconds=35999),
    )
    assert res_one_sec_before.status == SlaStatus.APPROACHING
    assert res_one_sec_before.elapsed_seconds == 35999
    assert res_one_sec_before.remaining_seconds == 1
    assert res_one_sec_before.breached_by_seconds == 0

    # Exactly at deadline (10 hours = 36000s)
    res_exact_deadline = SlaService.calculate_sla(
        request=req,
        policy=policy,
        as_of=created_at + timedelta(seconds=36000),
    )
    assert res_exact_deadline.status == SlaStatus.BREACHED
    assert res_exact_deadline.elapsed_seconds == 36000
    assert res_exact_deadline.remaining_seconds == 0
    assert res_exact_deadline.breached_by_seconds == 0

    # 1 second after deadline (36001s)
    res_one_sec_after = SlaService.calculate_sla(
        request=req,
        policy=policy,
        as_of=created_at + timedelta(seconds=36001),
    )
    assert res_one_sec_after.status == SlaStatus.BREACHED
    assert res_one_sec_after.elapsed_seconds == 36001
    assert res_one_sec_after.remaining_seconds == 0
    assert res_one_sec_after.breached_by_seconds == 1


def test_department_transfer_does_not_reset_sla():
    """Transferring a request between departments does NOT reset its clock.

    The started_at time remains anchored to created_at so departments cannot
    dodge SLA deadlines by bouncing requests to one another.
    """
    created_at = _utc_dt(day=1, hour=10)
    req = Request(
        id="req-transfer",
        created_at=created_at,
        department_id="dept-A",
        description="Transfer test",
        tracking_code="TRK-TRANS",
    )
    policy = SlaPolicyResponse(
        id="pol-trans",
        name="48h policy",
        target_hours=48,
        warning_threshold_percentage=80,
        is_active=True,
        created_at=_utc_dt(),
    )

    # 20 hours in, transferred to dept-B
    req.department_id = "dept-B"
    # Evaluation at 25 hours after creation
    eval_time = created_at + timedelta(hours=25)

    res = SlaService.calculate_sla(
        request=req,
        policy=policy,
        as_of=eval_time,
    )

    assert res.started_at == created_at
    assert res.elapsed_seconds == 25 * 3600
    assert res.remaining_seconds == 23 * 3600


def test_resolved_request_freezes_and_produces_no_future_breach():
    """A request resolved before deadline stops the clock at resolution time.

    Even if months pass, it remains RESOLVED_WITHIN_TARGET and never breaches.
    """
    created_at = _utc_dt(day=1, hour=10)
    resolved_at = created_at + timedelta(hours=10)  # Resolved in 10 hours

    req = Request(
        id="req-resolved",
        created_at=created_at,
        resolution_status=ResolutionStatus.RESOLVED,
        description="Resolved request",
        tracking_code="TRK-RES",
    )
    policy = SlaPolicyResponse(
        id="pol-24h",
        name="24h policy",
        target_hours=24,
        warning_threshold_percentage=80,
        is_active=True,
        created_at=_utc_dt(),
    )

    # Check 30 days later
    as_of_future = created_at + timedelta(days=30)
    res = SlaService.calculate_sla(
        request=req,
        policy=policy,
        as_of=as_of_future,
        stopped_at=resolved_at,
    )

    assert res.status == SlaStatus.RESOLVED_WITHIN_TARGET
    assert res.stopped_at == resolved_at
    assert res.elapsed_seconds == 10 * 3600
    assert res.remaining_seconds == 14 * 3600
    assert res.breached_by_seconds == 0


def test_soft_deleted_request_ignored():
    """Soft-deleted requests must be completely ignored by SLA calculation."""
    req = Request(
        id="req-del",
        created_at=_utc_dt(),
        deleted_at=_utc_dt(),
        description="Deleted request",
        tracking_code="TRK-DEL",
    )
    policy = SlaPolicyResponse(
        id="pol-1",
        name="policy",
        target_hours=24,
        warning_threshold_percentage=80,
        is_active=True,
        created_at=_utc_dt(),
    )
    assert SlaService.calculate_sla(request=req, policy=policy) is None


# ==============================================================================
# 2. Database & CRUD Tests (Resolution Hierarchy, Scoping, Soft Deletes)
# ==============================================================================


@pytest.mark.asyncio
async def test_sla_policy_crud_and_hierarchy(db_session: AsyncSession):
    """Verify policy CRUD and the priority resolution hierarchy:

    1. (category + department) > 2. category > 3. department > 4. global
    """
    dept = Department(name="SLA Test Department", is_active=True)
    cat = RequestCategory(name="SLA Test Category")
    db_session.add_all([dept, cat])
    await db_session.flush()

    # 1. Global policy (both None)
    global_pol = await SlaPolicyCRUD.create_policy(
        SlaPolicyCreate(
            name="Global Policy",
            target_hours=100,
            warning_threshold_percentage=80,
        ),
        db_session,
    )

    # Initially, request with dept resolves to global
    res = await SlaPolicyCRUD.resolve_policy_for_request(
        department_id=dept.id, request_category_id=None, db=db_session
    )
    assert res is not None
    assert res.id == global_pol.id

    # 2. Department policy
    dept_pol = await SlaPolicyCRUD.create_policy(
        SlaPolicyCreate(
            name="Dept Policy",
            department_id=dept.id,
            target_hours=48,
            warning_threshold_percentage=80,
        ),
        db_session,
    )
    res = await SlaPolicyCRUD.resolve_policy_for_request(
        department_id=dept.id, request_category_id=None, db=db_session
    )
    assert res.id == dept_pol.id

    # 3. Category policy overrides department policy
    cat_pol = await SlaPolicyCRUD.create_policy(
        SlaPolicyCreate(
            name="Cat Policy",
            request_category_id=cat.id,
            target_hours=24,
            warning_threshold_percentage=80,
        ),
        db_session,
    )
    res = await SlaPolicyCRUD.resolve_policy_for_request(
        department_id=dept.id, request_category_id=cat.id, db=db_session
    )
    assert res.id == cat_pol.id

    # 4. Exact (dept + cat) overrides category policy
    exact_pol = await SlaPolicyCRUD.create_policy(
        SlaPolicyCreate(
            name="Exact Policy",
            department_id=dept.id,
            request_category_id=cat.id,
            target_hours=12,
            warning_threshold_percentage=80,
        ),
        db_session,
    )
    res = await SlaPolicyCRUD.resolve_policy_for_request(
        department_id=dept.id, request_category_id=cat.id, db=db_session
    )
    assert res.id == exact_pol.id

    # Test update and soft delete
    updated = await SlaPolicyCRUD.update_policy(
        exact_pol.id, SlaPolicyUpdate(target_hours=8), db_session
    )
    assert updated.target_hours == 8

    deleted = await SlaPolicyCRUD.delete_policy(exact_pol.id, db_session)
    assert deleted is True

    # After deleting exact policy, should fall back to cat_pol
    res = await SlaPolicyCRUD.resolve_policy_for_request(
        department_id=dept.id, request_category_id=cat.id, db=db_session
    )
    assert res.id == cat_pol.id


# ==============================================================================
# 3. API Endpoints Tests (Role Permissions & Visibility Scoping)
# ==============================================================================


@pytest.mark.asyncio
async def test_sla_policy_admin_crud(
    admin_client: AsyncClient,
    department: Department,
):
    """Admin can create, read, update, and delete SLA policies."""
    create_payload = {
        "name": "Fen Isleri SLA",
        "department_id": department.id,
        "target_hours": 72,
        "warning_threshold_percentage": 80,
    }
    create_res = await admin_client.post("/sla-policy/", json=create_payload)
    assert create_res.status_code == 200
    policy_id = create_res.json()["id"]

    # Read
    read_res = await admin_client.get(f"/sla-policy/{policy_id}")
    assert read_res.status_code == 200
    assert read_res.json()["name"] == "Fen Isleri SLA"

    # Update
    patch_res = await admin_client.patch(
        f"/sla-policy/{policy_id}", json={"target_hours": 48}
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["target_hours"] == 48

    # Delete
    del_res = await admin_client.delete(f"/sla-policy/{policy_id}")
    assert del_res.status_code == 200
    assert del_res.json()["message"] == "sla-policy-deleted"


@pytest.mark.asyncio
async def test_sla_policy_staff_read_only(
    staff_client: AsyncClient,
    department: Department,
    db_session: AsyncSession,
):
    """Staff can read policies but cannot modify or delete them."""
    policy = SlaPolicy(
        name="Staff View SLA",
        department_id=department.id,
        target_hours=24,
        warning_threshold_percentage=80,
        is_active=True,
        created_at=_utc_dt(),
    )
    db_session.add(policy)
    await db_session.flush()

    # Staff can read
    read_res = await staff_client.get(f"/sla-policy/{policy.id}")
    assert read_res.status_code == 200
    assert read_res.json()["name"] == "Staff View SLA"

    # Staff cannot mutate
    patch_res = await staff_client.patch(
        f"/sla-policy/{policy.id}", json={"target_hours": 12}
    )
    assert patch_res.status_code == 403

    del_res = await staff_client.delete(f"/sla-policy/{policy.id}")
    assert del_res.status_code == 403


@pytest.mark.asyncio
async def test_sla_policy_unauthenticated_rejected(client: AsyncClient):
    """Unauthenticated access to SLA policies is rejected with 401."""
    res = await client.get("/sla-policy/")
    assert res.status_code == 401
    assert res.json()["detail"] == "unauthenticated"


@pytest.mark.asyncio
async def test_read_request_sla_staff_visibility(
    staff_client: AsyncClient,
    department: Department,
    db_session: AsyncSession,
):
    """Staff can only read SLA of requests belonging to their own department.

    Other department's requests return 404 (RequestCRUD._visibility_conditions).
    """
    other_dept = Department(name="Other Department 1", is_active=True)
    db_session.add(other_dept)
    await db_session.flush()

    # Own department request
    req_own = Request(
        id="req-own-1",
        department_id=department.id,
        description="Own department request",
        tracking_code="TRK-OWN1",
        created_at=_utc_dt(),
    )
    # Other department request
    req_other = Request(
        id="req-other-1",
        department_id=other_dept.id,
        description="Other department request",
        tracking_code="TRK-OTH1",
        created_at=_utc_dt(),
    )
    policy = SlaPolicy(
        name="Dept SLA",
        department_id=department.id,
        target_hours=24,
        warning_threshold_percentage=80,
        is_active=True,
        created_at=_utc_dt(),
    )
    db_session.add_all([req_own, req_other, policy])
    await db_session.flush()

    # Staff reading own request SLA -> 200
    res_own = await staff_client.get(f"/request/{req_own.id}/sla")
    assert res_own.status_code == 200
    assert res_own.json()["request_id"] == req_own.id
    assert res_own.json()["policy_id"] == policy.id

    # Staff reading other department's request SLA -> 404
    res_other = await staff_client.get(f"/request/{req_other.id}/sla")
    assert res_other.status_code == 404
    assert res_other.json()["detail"] == "request-not-found"


@pytest.mark.asyncio
async def test_read_request_sla_admin_access(
    admin_client: AsyncClient,
    db_session: AsyncSession,
):
    """Admin can view SLA for any request across all departments."""
    dept = Department(name="Admin View Dept", is_active=True)
    db_session.add(dept)
    await db_session.flush()

    req = Request(
        id="req-admin-view",
        department_id=dept.id,
        description="Admin view request",
        tracking_code="TRK-ADM1",
        created_at=_utc_dt(),
    )
    db_session.add(req)
    await db_session.flush()

    res = await admin_client.get(f"/request/{req.id}/sla")
    assert res.status_code == 200
    assert res.json()["request_id"] == req.id
    assert res.json()["status"] == SlaStatus.NO_POLICY


@pytest.mark.asyncio
async def test_read_request_sla_citizen_forbidden(
    client: AsyncClient,
    db_session: AsyncSession,
):
    """Citizens are forbidden from accessing SLA endpoints."""
    citizen = User(
        username="citizen_sla_user",
        email="citizen_sla_user@example.com",
        full_name="Citizen User",
        is_active=True,
        password_hash=hash_password("citizen-pass"),
    )
    req = Request(
        id="req-cit-test",
        description="Citizen request",
        tracking_code="TRK-CIT1",
        created_at=_utc_dt(),
    )
    db_session.add_all([citizen, req])
    await db_session.flush()

    token = create_access_token(citizen.id, Role.CITIZEN)
    client.headers["Authorization"] = f"Bearer {token}"

    res = await client.get(f"/request/{req.id}/sla")
    assert res.status_code == 403
    assert res.json()["detail"] == "insufficient-role"


# ==============================================================================
# 4. Cron Task & Graduated Alert Tests (Idempotency, Escalation, Freezing)
# ==============================================================================


@pytest.mark.asyncio
async def test_cron_sla_warning_approaching_alerts_staff(
    db_session: AsyncSession,
    monkeypatch,
):
    """When a request reaches the 80% threshold (APPROACHING),

    the cron task sends a warning email to the department staff.
    """
    mock_send = AsyncMock()
    monkeypatch.setattr(EmailService, "send_email", mock_send)

    dept = Department(name="Fen Isleri Cron Dept", is_active=True)
    db_session.add(dept)
    await db_session.flush()

    staff = DepartmentStaff(
        department_id=dept.id,
        first_name="Ali",
        last_name="Demir",
        email="ali.demir@belediye.gov.tr",
        is_active=True,
        password_hash=hash_password("staffpass"),
    )
    admin = Administrator(
        first_name="Kemal",
        last_name="Mudur",
        email="kemal.mudur@belediye.gov.tr",
        is_active=True,
        password_hash=hash_password("adminpass"),
    )
    policy = SlaPolicy(
        name="10h Policy",
        department_id=dept.id,
        target_hours=10,
        warning_threshold_percentage=80,
        is_active=True,
        created_at=_utc_dt(),
    )
    created_at = _utc_dt(hour=0)
    req = Request(
        id="req-warn-1",
        department_id=dept.id,
        description="Pothole in street",
        tracking_code="TRK-WARN1",
        created_at=created_at,
        resolution_status=ResolutionStatus.ONGOING,
    )
    db_session.add_all([staff, admin, policy, req])
    await db_session.flush()

    # 8.5 hours elapsed -> 85% elapsed (between 80% and 100% -> APPROACHING)
    as_of = created_at + timedelta(hours=8, minutes=30)
    dispatched = await cron_check_sla_violations(
        dispatch_async=False, as_of=as_of, db=db_session
    )

    assert dispatched == 1
    assert mock_send.await_count == 1
    call_args = mock_send.await_args
    assert call_args.kwargs["to_email"] == "ali.demir@belediye.gov.tr"
    assert "SLA Uyarısı" in call_args.kwargs["subject"]
    assert "TRK-WARN1" in call_args.kwargs["subject"]

    # Verify notification audit row in DB
    history = await RequestNotificationCRUD.read_notifications(
        req.id, skip=0, limit=10, db=db_session
    )
    assert history.total == 1
    assert history.notifications[0].event_type == NotificationEventType.SLA_WARNING
    assert history.notifications[0].status == NotificationStatus.SENT
    assert (
        history.notifications[0].idempotency_key
        == f"sla:warning:{req.id}:{staff.email}"
    )


@pytest.mark.asyncio
async def test_cron_sla_breach_alerts_both_staff_and_admin(
    db_session: AsyncSession,
    monkeypatch,
):
    """When a request exceeds 100% target (BREACHED),

    the cron task sends breach alerts to BOTH the department staff AND administrators.
    """
    mock_send = AsyncMock()
    monkeypatch.setattr(EmailService, "send_email", mock_send)

    dept = Department(name="Zabita Cron Dept", is_active=True)
    db_session.add(dept)
    await db_session.flush()

    staff = DepartmentStaff(
        department_id=dept.id,
        first_name="Zeynep",
        last_name="Kaya",
        email="zeynep.staff@belediye.gov.tr",
        is_active=True,
        password_hash=hash_password("staffpass"),
    )
    admin = Administrator(
        first_name="Ahmet",
        last_name="Baskan",
        email="ahmet.baskan@belediye.gov.tr",
        is_active=True,
        password_hash=hash_password("adminpass"),
    )
    policy = SlaPolicy(
        name="24h Policy",
        department_id=dept.id,
        target_hours=24,
        warning_threshold_percentage=80,
        is_active=True,
        created_at=_utc_dt(),
    )
    created_at = _utc_dt(day=1, hour=10)
    req = Request(
        id="req-breach-1",
        department_id=dept.id,
        description="Noise complaint",
        tracking_code="TRK-BREACH1",
        created_at=created_at,
        resolution_status=ResolutionStatus.ONGOING,
    )
    db_session.add_all([staff, admin, policy, req])
    await db_session.flush()

    # 30 hours elapsed -> 30 > 24 -> BREACHED
    as_of = created_at + timedelta(hours=30)
    dispatched = await cron_check_sla_violations(
        dispatch_async=False, as_of=as_of, db=db_session
    )

    # 1 alert to staff, 1 alert to admin -> total 2
    assert dispatched == 2
    assert mock_send.await_count == 2

    recipient_emails = [c.kwargs["to_email"] for c in mock_send.await_args_list]
    assert "zeynep.staff@belediye.gov.tr" in recipient_emails
    assert "ahmet.baskan@belediye.gov.tr" in recipient_emails

    # Verify audit rows in DB
    history = await RequestNotificationCRUD.read_notifications(
        req.id, skip=0, limit=10, db=db_session
    )
    assert history.total == 2
    event_types = {n.event_type for n in history.notifications}
    assert NotificationEventType.SLA_BREACH_STAFF in event_types
    assert NotificationEventType.SLA_BREACH_ADMIN in event_types


@pytest.mark.asyncio
async def test_cron_sla_idempotency_second_run_produces_no_duplicate_emails(
    db_session: AsyncSession,
    monkeypatch,
):
    """Running the cron task twice for the same ongoing breach produces ZERO new emails

    on the second run (idempotency key prevents duplicate sends).
    """
    mock_send = AsyncMock()
    monkeypatch.setattr(EmailService, "send_email", mock_send)

    dept = Department(name="Park Bahceler Dept", is_active=True)
    db_session.add(dept)
    await db_session.flush()

    staff = DepartmentStaff(
        department_id=dept.id,
        first_name="Hasan",
        last_name="Cicek",
        email="hasan.cicek@belediye.gov.tr",
        is_active=True,
        password_hash=hash_password("staffpass"),
    )
    admin = Administrator(
        first_name="Selahattin",
        last_name="Amir",
        email="selahattin.amir@belediye.gov.tr",
        is_active=True,
        password_hash=hash_password("adminpass"),
    )
    policy = SlaPolicy(
        name="12h Policy",
        department_id=dept.id,
        target_hours=12,
        warning_threshold_percentage=80,
        is_active=True,
        created_at=_utc_dt(),
    )
    created_at = _utc_dt(day=1, hour=8)
    req = Request(
        id="req-idem-1",
        department_id=dept.id,
        description="Broken swing",
        tracking_code="TRK-IDEM1",
        created_at=created_at,
        resolution_status=ResolutionStatus.ONGOING,
    )
    db_session.add_all([staff, admin, policy, req])
    await db_session.flush()

    # First cron run (breached at 15 hours)
    as_of_day1 = created_at + timedelta(hours=15)
    first_run = await cron_check_sla_violations(
        dispatch_async=False, as_of=as_of_day1, db=db_session
    )
    assert first_run == 2
    assert mock_send.await_count == 2

    # Second cron run next morning (breach continues, 39 hours elapsed)
    as_of_day2 = created_at + timedelta(hours=39)
    second_run = await cron_check_sla_violations(
        dispatch_async=False, as_of=as_of_day2, db=db_session
    )

    # ZERO new dispatches, mock_send await_count remains 2!
    assert second_run == 0
    assert mock_send.await_count == 2


@pytest.mark.asyncio
async def test_cron_sla_resolved_request_produces_no_alerts(
    db_session: AsyncSession,
    monkeypatch,
):
    """Resolved or closed requests must never trigger SLA warning or breach alerts."""
    mock_send = AsyncMock()
    monkeypatch.setattr(EmailService, "send_email", mock_send)

    dept = Department(name="Temizlik Dept", is_active=True)
    db_session.add(dept)
    await db_session.flush()

    staff = DepartmentStaff(
        department_id=dept.id,
        first_name="Murat",
        last_name="Can",
        email="murat.staff@belediye.gov.tr",
        is_active=True,
        password_hash=hash_password("staffpass"),
    )
    policy = SlaPolicy(
        name="6h Policy",
        department_id=dept.id,
        target_hours=6,
        warning_threshold_percentage=80,
        is_active=True,
        created_at=_utc_dt(),
    )
    # Request is RESOLVED
    req = Request(
        id="req-resolved-cron",
        department_id=dept.id,
        description="Cleaned street",
        tracking_code="TRK-RES-CRON",
        created_at=_utc_dt(day=1, hour=8),
        resolution_status=ResolutionStatus.RESOLVED,
    )
    db_session.add_all([staff, policy, req])
    await db_session.flush()

    as_of_future = _utc_dt(day=10, hour=12)
    dispatched = await cron_check_sla_violations(
        dispatch_async=False, as_of=as_of_future, db=db_session
    )

    assert dispatched == 0
    assert mock_send.await_count == 0


@pytest.mark.asyncio
async def test_cron_sla_failure_leaves_retryable(
    db_session: AsyncSession,
    monkeypatch,
):
    """If email delivery fails, status is marked FAILED,

    and the next cron run will re-attempt delivery.
    """
    mock_send = AsyncMock(side_effect=RuntimeError("SMTP connection dropped"))
    monkeypatch.setattr(EmailService, "send_email", mock_send)

    dept = Department(name="Fen Fail Dept", is_active=True)
    db_session.add(dept)
    await db_session.flush()

    staff = DepartmentStaff(
        department_id=dept.id,
        first_name="Serkan",
        last_name="Genc",
        email="serkan.staff@belediye.gov.tr",
        is_active=True,
        password_hash=hash_password("staffpass"),
    )
    policy = SlaPolicy(
        name="10h Fail Policy",
        department_id=dept.id,
        target_hours=10,
        warning_threshold_percentage=80,
        is_active=True,
        created_at=_utc_dt(),
    )
    created_at = _utc_dt(hour=0)
    req = Request(
        id="req-fail-1",
        department_id=dept.id,
        description="Road repair",
        tracking_code="TRK-FAIL1",
        created_at=created_at,
        resolution_status=ResolutionStatus.ONGOING,
    )
    db_session.add_all([staff, policy, req])
    await db_session.flush()

    as_of = created_at + timedelta(hours=9)
    # Delivery fails and raises inside task, caught during execution
    with pytest.raises(RuntimeError, match="SMTP connection dropped"):
        await cron_check_sla_violations(
            dispatch_async=False, as_of=as_of, db=db_session
        )

    # Check that notification was recorded as FAILED
    history = await RequestNotificationCRUD.read_notifications(
        req.id, skip=0, limit=10, db=db_session
    )
    assert history.total == 1
    assert history.notifications[0].status == NotificationStatus.FAILED

    # Now SMTP is restored
    mock_send_success = AsyncMock()
    monkeypatch.setattr(EmailService, "send_email", mock_send_success)

    # Next cron run should retry the failed notification
    retried = await cron_check_sla_violations(
        dispatch_async=False, as_of=as_of, db=db_session
    )
    assert retried == 1
    assert mock_send_success.await_count == 1
    updated_history = await RequestNotificationCRUD.read_notifications(
        req.id, skip=0, limit=10, db=db_session
    )
    assert updated_history.notifications[0].status == NotificationStatus.SENT


# ==============================================================================
# 5. Reporting Endpoints & Visibility Tests (Scoping, Filtering, Summary)
# ==============================================================================


@pytest.mark.asyncio
async def test_read_sla_violations_staff_visibility_isolation(
    staff_client: AsyncClient,
    department: Department,
    db_session: AsyncSession,
):
    """Staff can only list SLA violations of their own department.

    Other department's violations are strictly excluded from the list.
    """
    other_dept = Department(name="Diger Birim Violations", is_active=True)
    db_session.add(other_dept)
    await db_session.flush()

    # Policy: 10h target
    pol_own = SlaPolicy(
        name="Own Dept Policy",
        department_id=department.id,
        target_hours=10,
        warning_threshold_percentage=80,
        is_active=True,
        created_at=_utc_dt(),
    )
    pol_other = SlaPolicy(
        name="Other Dept Policy",
        department_id=other_dept.id,
        target_hours=10,
        warning_threshold_percentage=80,
        is_active=True,
        created_at=_utc_dt(),
    )

    created_long_ago = _utc_dt(day=1, hour=0)
    # Own department breached request
    req_own = Request(
        id="req-own-viol",
        department_id=department.id,
        description="Own breached request",
        tracking_code="TRK-OWN-V",
        created_at=created_long_ago,
        resolution_status=ResolutionStatus.ONGOING,
    )
    # Other department breached request
    req_other = Request(
        id="req-other-viol",
        department_id=other_dept.id,
        description="Other breached request",
        tracking_code="TRK-OTH-V",
        created_at=created_long_ago,
        resolution_status=ResolutionStatus.ONGOING,
    )
    db_session.add_all([pol_own, pol_other, req_own, req_other])
    await db_session.flush()

    # Staff queries violations
    res = await staff_client.get("/request/sla/violations")
    assert res.status_code == 200
    data = res.json()
    assert data["total"] == 1
    returned_ids = [item["request_id"] for item in data["items"]]
    assert req_own.id in returned_ids
    assert req_other.id not in returned_ids


@pytest.mark.asyncio
async def test_read_sla_violations_admin_sees_all(
    admin_client: AsyncClient,
    db_session: AsyncSession,
):
    """Administrators can list SLA violations across all departments."""
    dept1 = Department(name="Dept 1 Admin Viol", is_active=True)
    dept2 = Department(name="Dept 2 Admin Viol", is_active=True)
    db_session.add_all([dept1, dept2])
    await db_session.flush()

    pol = SlaPolicy(
        name="Global 10h",
        target_hours=10,
        warning_threshold_percentage=80,
        is_active=True,
        created_at=_utc_dt(),
    )
    created_long_ago = _utc_dt(day=1, hour=0)
    req1 = Request(
        id="req-adm-v1",
        department_id=dept1.id,
        description="Dept 1 request",
        tracking_code="TRK-ADM-V1",
        created_at=created_long_ago,
        resolution_status=ResolutionStatus.ONGOING,
    )
    req2 = Request(
        id="req-adm-v2",
        department_id=dept2.id,
        description="Dept 2 request",
        tracking_code="TRK-ADM-V2",
        created_at=created_long_ago,
        resolution_status=ResolutionStatus.ONGOING,
    )
    db_session.add_all([pol, req1, req2])
    await db_session.flush()

    res = await admin_client.get("/request/sla/violations")
    assert res.status_code == 200
    data = res.json()
    returned_ids = [item["request_id"] for item in data["items"]]
    assert req1.id in returned_ids
    assert req2.id in returned_ids


@pytest.mark.asyncio
async def test_read_sla_violations_citizen_forbidden(
    client: AsyncClient,
    db_session: AsyncSession,
):
    """Citizens cannot access SLA violation reports (403 Forbidden)."""
    citizen = User(
        username="citizen_sla_viol",
        email="citizen_sla_viol@example.com",
        full_name="Citizen User Viol",
        is_active=True,
        password_hash=hash_password("citizen-pass"),
    )
    db_session.add(citizen)
    await db_session.flush()

    token = create_access_token(citizen.id, Role.CITIZEN)
    client.headers["Authorization"] = f"Bearer {token}"

    res = await client.get("/request/sla/violations")
    assert res.status_code == 403
    assert res.json()["detail"] == "insufficient-role"


@pytest.mark.asyncio
async def test_read_sla_report_summary(
    admin_client: AsyncClient,
    db_session: AsyncSession,
):
    """Admin can fetch executive SLA summary report showing compliance metrics."""
    dept = Department(name="Rapor Dept", is_active=True)
    db_session.add(dept)
    await db_session.flush()

    pol = SlaPolicy(
        name="Rapor Policy",
        department_id=dept.id,
        target_hours=10,
        warning_threshold_percentage=80,
        is_active=True,
        created_at=_utc_dt(),
    )
    req_breached = Request(
        id="req-rep-breached",
        department_id=dept.id,
        description="Overdue request",
        tracking_code="TRK-REP-B",
        created_at=_utc_dt(day=1, hour=0),
        resolution_status=ResolutionStatus.ONGOING,
    )
    db_session.add_all([pol, req_breached])
    await db_session.flush()

    res = await admin_client.get("/report/sla")
    assert res.status_code == 200
    data = res.json()
    assert data["total_evaluated"] >= 1
    assert data["breached_count"] >= 1
    assert "departments" in data
