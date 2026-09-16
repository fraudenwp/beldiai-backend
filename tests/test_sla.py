"""Tests for SLA definition, calculation engine, and policy management."""

from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.constants.resolution_status import ResolutionStatus
from src.constants.role import Role
from src.constants.sla_status import SlaStatus
from src.crud.sla_policy import SlaPolicyCRUD
from src.models.categories.basemodels.for_sqlmodels.sla_policy import (
    SlaPolicyResponse,
)
from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.request import Request
from src.models.categories.sqlmodels.request_category import RequestCategory
from src.models.categories.sqlmodels.sla_policy import (
    SlaPolicy,
    SlaPolicyCreate,
    SlaPolicyUpdate,
)
from src.models.categories.sqlmodels.user import User
from src.services.sla import SlaService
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
