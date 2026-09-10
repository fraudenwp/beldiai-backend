"""Tests for citizen email notifications, idempotency guards, and audit trail."""

import smtplib
from collections.abc import AsyncGenerator
from typing import Tuple
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.constants.notification_channel import NotificationChannel
from src.constants.notification_event_type import NotificationEventType
from src.constants.notification_status import NotificationStatus
from src.constants.resolution_status import ResolutionStatus
from src.constants.review_status import ReviewStatus
from src.constants.role import Role
from src.crud.request_notification import RequestNotificationCRUD
from src.database import get_session
from src.main import app
from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.department_staff import DepartmentStaff
from src.models.categories.sqlmodels.request import Request
from src.models.categories.sqlmodels.user import User
from src.services.email import EmailService
from src.tasks.categories.request import (
    notify_request_created_task,
    notify_request_department_assigned_task,
    notify_request_status_changed_task,
)
from src.utils.email_templates import (
    render_department_assigned_email,
    render_request_created_email,
    render_resolution_status_email,
)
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
async def citizen_user(db_session: AsyncSession) -> User:
    """A registered citizen with an active account and verified email."""
    user = User(
        username="ayse.vatandas",
        email="ayse@example.com",
        full_name="Ayşe Vatandaş",
        is_active=True,
        password_hash=hash_password("citizen-pass-123"),
    )
    db_session.add(user)
    await db_session.flush()
    return user


@pytest_asyncio.fixture
async def staff_client(
    client: AsyncClient,
    db_session: AsyncSession,
    departments: Tuple[Department, Department],
) -> AsyncClient:
    """Staff belonging to Department 1."""
    dept1, _ = departments
    staff = DepartmentStaff(
        department_id=dept1.id,
        first_name="Can",
        last_name="Memur",
        email="can@example.com",
        password_hash=hash_password("staff-secret"),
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
    """Staff belonging to Department 2."""
    _, dept2 = departments
    staff2 = DepartmentStaff(
        department_id=dept2.id,
        first_name="Burak",
        last_name="Memur",
        email="burak@example.com",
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
async def citizen_request(
    db_session: AsyncSession,
    citizen_user: User,
    departments: Tuple[Department, Department],
) -> Request:
    """A sample request filed by a registered citizen."""
    dept1, _ = departments
    req = Request(
        user_id=citizen_user.id,
        department_id=dept1.id,
        description="Sokak lambası arızası bildirimi",
        tracking_code="TRK-NOTIF-0001",
        review_status=ReviewStatus.PENDING,
        resolution_status=ResolutionStatus.ONGOING,
    )
    db_session.add(req)
    await db_session.flush()
    return req


# ---------------------------------------------------------------------------
# 1. Template Rendering Tests
# ---------------------------------------------------------------------------


def test_render_request_created_email():
    """Verify template contains tracking code, warning to keep it, and no credentials."""
    subject, body = render_request_created_email("TRK-TEST-1234", "Beldiye")
    assert "TRK-TEST-1234" in subject
    assert "TRK-TEST-1234" in body
    assert "Lütfen takip kodunuzu kaydetmeyi unutmayınız" in body
    assert "Beldiye" in subject
    assert "password" not in body.lower()
    assert "token" not in body.lower()


def test_render_department_assigned_email():
    """Verify department assignment template contains department name and tracking code."""
    subject, body = render_department_assigned_email(
        "TRK-TEST-1234", "Fen İşleri Müdürlüğü", "Beldiye"
    )
    assert "TRK-TEST-1234" in subject
    assert "Fen İşleri Müdürlüğü" in body
    assert "Beldiye" in body


def test_render_resolution_status_email():
    """Verify resolved and rejected terminal status templates."""
    # Resolved
    sub_res, body_res = render_resolution_status_email(
        "TRK-TEST-1234",
        is_resolved=True,
        resolution_description="Lamba onarıldı",
        municipality_name="Beldiye",
    )
    assert "Çözüldü" in sub_res
    assert "Lamba onarıldı" in body_res

    # Rejected / Unresolved
    sub_rej, body_rej = render_resolution_status_email(
        "TRK-TEST-1234",
        is_resolved=False,
        resolution_description="Görev alanımız dışındadır",
        municipality_name="Beldiye",
    )
    assert "Sonuçlandı" in sub_rej
    assert "Görev alanımız dışındadır" in body_rej


# ---------------------------------------------------------------------------
# 2. Email Delivery and Idempotency Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_notify_request_created_task_success(
    db_session: AsyncSession,
    citizen_request: Request,
    citizen_user: User,
    monkeypatch,
):
    """Task delivers email over EmailService without hitting SMTP server, records SENT."""
    mock_send = AsyncMock()
    monkeypatch.setattr(EmailService, "send_email", mock_send)

    await notify_request_created_task(citizen_request.id, db=db_session)

    assert mock_send.await_count == 1
    call_args = mock_send.await_args
    assert call_args.kwargs["to_email"] == citizen_user.email
    assert citizen_request.tracking_code in call_args.kwargs["subject"]
    assert citizen_request.tracking_code in call_args.kwargs["body"]

    # Verify notification audit record in DB
    history = await RequestNotificationCRUD.read_notifications(
        citizen_request.id, skip=0, limit=10, db=db_session
    )
    assert history.total == 1
    record = history.notifications[0]
    assert record.event_type == NotificationEventType.REQUEST_CREATED
    assert record.status == NotificationStatus.SENT
    assert record.recipient == citizen_user.email
    assert record.channel == NotificationChannel.EMAIL
    assert record.sent_at is not None


@pytest.mark.asyncio
async def test_idempotency_duplicate_event_does_not_send_twice(
    db_session: AsyncSession,
    citizen_request: Request,
    monkeypatch,
):
    """Running the notification task twice for the same event sends only one email."""
    mock_send = AsyncMock()
    monkeypatch.setattr(EmailService, "send_email", mock_send)

    # First execution: sends email
    await notify_request_created_task(citizen_request.id, db=db_session)
    assert mock_send.await_count == 1

    # Second execution (e.g. taskiq retry or duplicate enqueue): must be skipped
    await notify_request_created_task(citizen_request.id, db=db_session)
    assert mock_send.await_count == 1  # Not incremented!

    # Verify only one audit row exists with SENT status
    history = await RequestNotificationCRUD.read_notifications(
        citizen_request.id, skip=0, limit=10, db=db_session
    )
    assert history.total == 1
    assert history.notifications[0].status == NotificationStatus.SENT


# ---------------------------------------------------------------------------
# 3. Guest (without email) and Anonymous Handling Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_guest_request_without_email_skipped_silently(
    db_session: AsyncSession,
    departments: Tuple[Department, Department],
    monkeypatch,
):
    """Guest request with only name and no email skips sending silently, logs SKIPPED."""
    dept1, _ = departments
    guest_req = Request(
        guest_name="Mehmet Bey",
        guest_email=None,
        department_id=dept1.id,
        description="Park bankı kırık",
        tracking_code="TRK-GUEST-0001",
    )
    db_session.add(guest_req)
    await db_session.flush()

    mock_send = AsyncMock()
    monkeypatch.setattr(EmailService, "send_email", mock_send)

    await notify_request_created_task(guest_req.id, db=db_session)

    # No email attempt
    assert mock_send.await_count == 0

    # Audit record shows SKIPPED
    history = await RequestNotificationCRUD.read_notifications(
        guest_req.id, skip=0, limit=10, db=db_session
    )
    assert history.total == 1
    assert history.notifications[0].status == NotificationStatus.SKIPPED
    assert "İletişim e-postası bulunamadı" in history.notifications[0].error_message


@pytest.mark.asyncio
async def test_anonymous_request_skipped(
    db_session: AsyncSession,
    departments: Tuple[Department, Department],
    monkeypatch,
):
    """Anonymous request skips notification intentionally and logs SKIPPED."""
    dept1, _ = departments
    anon_req = Request(
        guest_name="Anonim Vatandaş",
        guest_email="anon@example.com",
        is_anonymous=True,
        department_id=dept1.id,
        description="Gürültü şikayeti",
        tracking_code="TRK-ANON-0001",
    )
    db_session.add(anon_req)
    await db_session.flush()

    mock_send = AsyncMock()
    monkeypatch.setattr(EmailService, "send_email", mock_send)

    await notify_request_created_task(anon_req.id, db=db_session)

    assert mock_send.await_count == 0
    history = await RequestNotificationCRUD.read_notifications(
        anon_req.id, skip=0, limit=10, db=db_session
    )
    assert history.total == 1
    assert history.notifications[0].status == NotificationStatus.SKIPPED
    assert "Anonim talep" in history.notifications[0].error_message


# ---------------------------------------------------------------------------
# 4. Provider Failure Resilience Test
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_provider_failure_does_not_break_request(
    db_session: AsyncSession,
    citizen_request: Request,
    monkeypatch,
):
    """When SMTP delivery raises an error, the request row remains intact and FAILED is recorded."""
    mock_send = AsyncMock(
        side_effect=smtplib.SMTPConnectError(421, b"Connection refused")
    )
    monkeypatch.setattr(EmailService, "send_email", mock_send)

    with pytest.raises(smtplib.SMTPConnectError):
        await notify_request_created_task(citizen_request.id, db=db_session)

    # Request in DB is intact
    await db_session.refresh(citizen_request)
    assert citizen_request.id is not None
    assert citizen_request.tracking_code == "TRK-NOTIF-0001"

    # Notification record is marked FAILED with reason
    history = await RequestNotificationCRUD.read_notifications(
        citizen_request.id, skip=0, limit=10, db=db_session
    )
    assert history.total == 1
    assert history.notifications[0].status == NotificationStatus.FAILED
    assert "Connection refused" in history.notifications[0].error_message


# ---------------------------------------------------------------------------
# 5. Department Assignment and Terminal Status Tasks
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_notify_request_department_assigned(
    db_session: AsyncSession,
    citizen_request: Request,
    departments: Tuple[Department, Department],
    monkeypatch,
):
    """Department assignment triggers departmental email and is idempotent."""
    _, dept2 = departments
    mock_send = AsyncMock()
    monkeypatch.setattr(EmailService, "send_email", mock_send)

    await notify_request_department_assigned_task(
        citizen_request.id, dept2.id, db=db_session
    )
    assert mock_send.await_count == 1
    assert dept2.name in mock_send.await_args.kwargs["body"]

    # Re-running for same department does not re-send
    await notify_request_department_assigned_task(
        citizen_request.id, dept2.id, db=db_session
    )
    assert mock_send.await_count == 1


@pytest.mark.asyncio
async def test_notify_request_status_changed_resolved(
    db_session: AsyncSession,
    citizen_request: Request,
    monkeypatch,
):
    """Resolved status triggers resolution email and is idempotent."""
    mock_send = AsyncMock()
    monkeypatch.setattr(EmailService, "send_email", mock_send)

    await notify_request_status_changed_task(
        citizen_request.id,
        NotificationEventType.STATUS_RESOLVED.value,
        resolution_description="Yol çukuru asfaltlandı",
        db=db_session,
    )
    assert mock_send.await_count == 1
    assert "Yol çukuru asfaltlandı" in mock_send.await_args.kwargs["body"]

    # Re-running does not duplicate
    await notify_request_status_changed_task(
        citizen_request.id,
        NotificationEventType.STATUS_RESOLVED.value,
        resolution_description="Yol çukuru asfaltlandı",
        db=db_session,
    )
    assert mock_send.await_count == 1


# ---------------------------------------------------------------------------
# 6. Audit Trail Endpoint Authorization & Leakage Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_read_notifications_unauthenticated(
    client: AsyncClient,
    citizen_request: Request,
):
    """Unauthenticated access returns 401."""
    res = await client.get(f"/request/{citizen_request.id}/notifications/")
    assert res.status_code == 401


@pytest.mark.asyncio
async def test_read_notifications_citizen_forbidden(
    client: AsyncClient,
    citizen_user: User,
    citizen_request: Request,
):
    """Citizen role cannot access operator audit trail (returns 403)."""
    token = create_access_token(citizen_user.id, Role.CITIZEN)
    client.headers["Authorization"] = f"Bearer {token}"
    res = await client.get(f"/request/{citizen_request.id}/notifications/")
    assert res.status_code == 403


@pytest.mark.asyncio
async def test_read_notifications_other_department_staff_returns_404(
    other_staff_client: AsyncClient,
    citizen_request: Request,
):
    """Staff of Department 2 cannot see Department 1 notifications, gets 404 with zero existence leak."""
    res = await other_staff_client.get(f"/request/{citizen_request.id}/notifications/")
    assert res.status_code == 404
    assert res.json()["detail"] == "request-not-found"


@pytest.mark.asyncio
async def test_read_notifications_staff_and_admin_success(
    staff_client: AsyncClient,
    admin_client: AsyncClient,
    citizen_request: Request,
    db_session: AsyncSession,
    monkeypatch,
):
    """Authorized staff and administrator can fetch paginated notification history."""
    mock_send = AsyncMock()
    monkeypatch.setattr(EmailService, "send_email", mock_send)
    await notify_request_created_task(citizen_request.id, db=db_session)

    # Same department staff
    staff_res = await staff_client.get(f"/request/{citizen_request.id}/notifications/")
    assert staff_res.status_code == 200
    staff_data = staff_res.json()
    assert staff_data["total"] == 1
    assert staff_data["notifications"][0]["status"] == NotificationStatus.SENT

    # Administrator
    admin_res = await admin_client.get(f"/request/{citizen_request.id}/notifications/")
    assert admin_res.status_code == 200
    admin_data = admin_res.json()
    assert admin_data["total"] == 1
