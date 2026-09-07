"""Tests for petition (dilekçe) template rendering and the generate/read/edit
endpoints.
"""

from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.constants.env import BELEDIYE_ADI
from src.constants.role import Role
from src.crud.request import RequestCRUD
from src.database import get_session
from src.main import app
from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.department_staff import DepartmentStaff
from src.models.categories.sqlmodels.request import Request, RequestCreate
from src.models.categories.sqlmodels.request_category import RequestCategory
from src.models.categories.sqlmodels.request_type import RequestType
from src.models.categories.sqlmodels.user import User
from src.utils.password import hash_password
from src.utils.petition_template import render_petition_text
from src.utils.token import create_access_token

# ---------------------------------------------------------------------------
# Template rendering (pure function, no DB)
# ---------------------------------------------------------------------------


def test_render_petition_text_includes_required_sections():
    """The template must carry every element Law 3071 / the task spec asks
    for: salutation, subject, body, the closing phrase, date, and the
    applicant's name -- even though address/phone are placeholders (see
    petition_template's module docstring for why)."""
    request = Request(
        description="Sokak lambası bir haftadır yanmıyor.",
        guest_name="Ahmet Yılmaz",
        tracking_code="TRK-ABC123",
    )
    request.request_type = RequestType(name="Şikayet")
    request.request_category = RequestCategory(name="Aydınlatma")
    request.department = Department(name="Altyapı Müdürlüğü")

    text = render_petition_text(request)

    assert f"{BELEDIYE_ADI} BAŞKANLIĞINA" in text
    assert "Konu: Aydınlatma - Şikayet (Talep No: TRK-ABC123)" in text
    assert "İlgili Birim: Altyapı Müdürlüğü" in text
    assert "Sokak lambası bir haftadır yanmıyor." in text
    assert "Gereğini bilgilerinize arz ederim." in text
    assert "Tarih:" in text
    assert "Ad Soyad: Ahmet Yılmaz" in text


def test_render_petition_text_placeholders_missing_guest_fields():
    """A guest request has no address/phone at all, and may have no name --
    the template must still render, with a readable placeholder, never a
    crash (KeyError/AttributeError)."""
    request = Request(description="Su borusu patlamış.", tracking_code="TRK-XYZ999")

    text = render_petition_text(request)

    assert "Adres: [Belirtilmemiş]" in text
    assert "Telefon: [Belirtilmemiş]" in text
    assert "İlgili Birim: [Belirtilmemiş]" in text
    assert "Ad Soyad: [Belirtilmemiş]" in text
    assert "Konu: Genel" in text


def test_render_petition_text_prefers_account_name_over_guest_name():
    """A signed-in citizen's request carries both `user` and (usually empty)
    guest fields; the account name must win."""
    request = Request(description="Test", tracking_code="TRK-USR001")
    request.user = User(
        username="test",
        email="test@example.com",
        full_name="Hesap Sahibi",
        password_hash="x",
    )
    request.guest_name = "Should Not Appear"

    text = render_petition_text(request)

    assert "Ad Soyad: Hesap Sahibi" in text
    assert "Should Not Appear" not in text


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def department(db_session: AsyncSession) -> Department:
    dept = Department(name="Fen İşleri", is_active=True)
    db_session.add(dept)
    await db_session.flush()
    return dept


@pytest_asyncio.fixture
async def other_department(db_session: AsyncSession) -> Department:
    dept = Department(name="Park ve Bahçeler", is_active=True)
    db_session.add(dept)
    await db_session.flush()
    return dept


@pytest_asyncio.fixture
async def staff_client(
    client: AsyncClient, db_session: AsyncSession, department: Department
) -> AsyncClient:
    staff = DepartmentStaff(
        department_id=department.id,
        first_name="Test",
        last_name="Personel",
        email="petition-staff@example.com",
        password_hash=hash_password("test-password-123"),
    )
    db_session.add(staff)
    await db_session.flush()

    token = create_access_token(staff.id, Role.STAFF)
    client.headers["Authorization"] = f"Bearer {token}"
    return client


@pytest_asyncio.fixture
async def other_staff_client(
    db_session: AsyncSession, other_department: Department
) -> AsyncGenerator[AsyncClient, None]:
    """Independent client (not the shared `client` fixture), so a test can
    hold this alongside another authenticated session at once."""
    staff = DepartmentStaff(
        department_id=other_department.id,
        first_name="Other",
        last_name="Personel",
        email="petition-other-staff@example.com",
        password_hash=hash_password("test-password-123"),
    )
    db_session.add(staff)
    await db_session.flush()
    token = create_access_token(staff.id, Role.STAFF)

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
async def citizen(db_session: AsyncSession) -> User:
    citizen = User(
        username="petitioncitizen",
        email="petitioncitizen@example.com",
        full_name="Test Vatandaş",
        password_hash=hash_password("test-password-123"),
    )
    db_session.add(citizen)
    await db_session.flush()
    return citizen


@pytest_asyncio.fixture
async def citizen_client(
    db_session: AsyncSession, citizen: User
) -> AsyncGenerator[AsyncClient, None]:
    """Independent client (not the shared `client` fixture), so a test can
    hold a staff session and a citizen session open at once."""
    token = create_access_token(citizen.id, Role.CITIZEN)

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
async def own_request(
    db_session: AsyncSession, department: Department, citizen: User
) -> Request:
    return await RequestCRUD.create_request(
        RequestCreate(
            user_id=citizen.id,
            department_id=department.id,
            description="Kendi talebim.",
        ),
        db_session,
    )


@pytest_asyncio.fixture
async def guest_request_in_department(
    db_session: AsyncSession, department: Department
) -> Request:
    return await RequestCRUD.create_request(
        RequestCreate(
            guest_name="Guest Vatandaş",
            department_id=department.id,
            description="Misafir talebi.",
        ),
        db_session,
    )


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_staff_can_generate_petition_for_own_department_request(
    staff_client: AsyncClient, guest_request_in_department: Request
):
    response = await staff_client.post(
        f"/request/{guest_request_in_department.id}/petition"
    )
    assert response.status_code == 200
    body = response.json()
    assert body["request_id"] == guest_request_in_department.id
    assert "Misafir talebi." in body["content"]


@pytest.mark.asyncio
async def test_generating_twice_returns_409(
    staff_client: AsyncClient, guest_request_in_department: Request
):
    first = await staff_client.post(
        f"/request/{guest_request_in_department.id}/petition"
    )
    assert first.status_code == 200

    second = await staff_client.post(
        f"/request/{guest_request_in_department.id}/petition"
    )
    assert second.status_code == 409
    assert second.json()["detail"] == "petition-already-exists"


@pytest.mark.asyncio
async def test_staff_cannot_generate_petition_outside_own_department(
    other_staff_client: AsyncClient, guest_request_in_department: Request
):
    """Staff scoped to another department gets the same response as a
    missing request -- no information leak about the request existing."""
    response = await other_staff_client.post(
        f"/request/{guest_request_in_department.id}/petition"
    )
    assert response.status_code == 404
    assert response.json()["detail"] == "request-not-found"


@pytest.mark.asyncio
async def test_generating_for_nonexistent_request_returns_same_404(
    staff_client: AsyncClient,
):
    """Same detail as the out-of-scope case above -- the two are
    indistinguishable to the caller."""
    response = await staff_client.post("/request/does-not-exist/petition")
    assert response.status_code == 404
    assert response.json()["detail"] == "request-not-found"


@pytest.mark.asyncio
async def test_citizen_cannot_generate_petition(
    citizen_client: AsyncClient, own_request: Request
):
    response = await citizen_client.post(f"/request/{own_request.id}/petition")
    assert response.status_code == 403
    assert response.json()["detail"] == "insufficient-role"


@pytest.mark.asyncio
async def test_unauthenticated_cannot_generate_petition(
    client: AsyncClient, guest_request_in_department: Request
):
    response = await client.post(f"/request/{guest_request_in_department.id}/petition")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_generating_for_guest_request_with_no_name_uses_placeholder(
    staff_client: AsyncClient, db_session: AsyncSession, department: Department
):
    """A guest can file with only guest_email (no guest_name) -- generation
    must still succeed, with a placeholder standing in for the name."""
    request = await RequestCRUD.create_request(
        RequestCreate(
            guest_email="anon@example.com",
            department_id=department.id,
            description="İsimsiz misafir talebi.",
        ),
        db_session,
    )

    response = await staff_client.post(f"/request/{request.id}/petition")
    assert response.status_code == 200
    assert "[Belirtilmemiş]" in response.json()["content"]


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_citizen_can_read_own_petition(
    staff_client: AsyncClient,
    citizen_client: AsyncClient,
    own_request: Request,
):
    generated = await staff_client.post(f"/request/{own_request.id}/petition")
    assert generated.status_code == 200

    response = await citizen_client.get(f"/request/{own_request.id}/petition")
    assert response.status_code == 200
    assert response.json()["content"] == generated.json()["content"]


@pytest.mark.asyncio
async def test_citizen_cannot_read_others_petition(
    staff_client: AsyncClient,
    db_session: AsyncSession,
    guest_request_in_department: Request,
):
    generated = await staff_client.post(
        f"/request/{guest_request_in_department.id}/petition"
    )
    assert generated.status_code == 200

    other_citizen = User(
        username="othercitizen",
        email="othercitizen@example.com",
        full_name="Başka Vatandaş",
        password_hash=hash_password("test-password-123"),
    )
    db_session.add(other_citizen)
    await db_session.flush()
    token = create_access_token(other_citizen.id, Role.CITIZEN)

    async def _override_get_session():
        yield db_session

    app.dependency_overrides[get_session] = _override_get_session
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://test",
        headers={"Authorization": f"Bearer {token}"},
    ) as other_client:
        response = await other_client.get(
            f"/request/{guest_request_in_department.id}/petition"
        )
    assert response.status_code == 404
    assert response.json()["detail"] == "petition-not-found"


@pytest.mark.asyncio
async def test_reading_ungenerated_petition_returns_404(
    staff_client: AsyncClient, guest_request_in_department: Request
):
    """The request exists and is in scope, but no petition has been
    generated yet -- still a plain 404, not a 500."""
    response = await staff_client.get(
        f"/request/{guest_request_in_department.id}/petition"
    )
    assert response.status_code == 404
    assert response.json()["detail"] == "petition-not-found"


# ---------------------------------------------------------------------------
# Editing
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_staff_can_edit_petition_content(
    staff_client: AsyncClient, guest_request_in_department: Request
):
    generated = await staff_client.post(
        f"/request/{guest_request_in_department.id}/petition"
    )
    assert generated.status_code == 200

    response = await staff_client.patch(
        f"/request/{guest_request_in_department.id}/petition",
        json={"content": "Elle düzeltilmiş dilekçe metni."},
    )
    assert response.status_code == 200
    assert response.json()["content"] == "Elle düzeltilmiş dilekçe metni."


@pytest.mark.asyncio
async def test_citizen_cannot_edit_petition(
    staff_client: AsyncClient,
    citizen_client: AsyncClient,
    own_request: Request,
):
    generated = await staff_client.post(f"/request/{own_request.id}/petition")
    assert generated.status_code == 200

    response = await citizen_client.patch(
        f"/request/{own_request.id}/petition",
        json={"content": "Vatandaş değiştirmeye çalışıyor."},
    )
    assert response.status_code == 403
    assert response.json()["detail"] == "insufficient-role"
