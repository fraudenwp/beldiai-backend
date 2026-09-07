"""Pytest fixtures for BeldiAI backend tests.

Tests run against their own database, never the one DATABASE_URL points at:
the suite calls create_all and writes rows, and doing that to a developer's
working database would quietly destroy whatever they had in it. Override
TEST_DATABASE_URL to point somewhere else.

Each test runs inside a transaction that is rolled back afterwards, so tests
cannot see each other's rows and order never matters.
"""

import asyncio
import os
import sys
from collections.abc import AsyncGenerator

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel

import src.models.categories.sqlmodels  # noqa: F401
from src.constants.role import Role
from src.crud.request import RequestCRUD
from src.database import get_session
from src.main import app
from src.models.categories.basemodels.for_sqlmodels.request import RequestResponse
from src.models.categories.sqlmodels.administrator import Administrator
from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.department_staff import DepartmentStaff
from src.models.categories.sqlmodels.request import RequestCreate
from src.utils.password import hash_password
from src.utils.token import create_access_token

TEST_DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://beldi:beldi@db:5432/beldi_test",
)


@pytest_asyncio.fixture(scope="session")
async def test_engine():
    """Engine for the test database, with the schema built once per session."""
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    async with engine.begin() as conn:
        await conn.execute(
            __import__("sqlalchemy").text("CREATE EXTENSION IF NOT EXISTS citext")
        )
        await conn.run_sync(SQLModel.metadata.drop_all)
        await conn.run_sync(SQLModel.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(test_engine) -> AsyncGenerator[AsyncSession, None]:
    """A session bound to a transaction that is rolled back after the test.

    The rollback is what keeps tests independent: rows a test inserts are
    never visible to the next one, so nothing has to be cleaned up by hand
    and the suite gives the same result in any order.
    """
    async with test_engine.connect() as connection:
        transaction = await connection.begin()
        session_factory = async_sessionmaker(
            bind=connection,
            class_=AsyncSession,
            autoflush=False,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        async with session_factory() as session:
            yield session
        await transaction.rollback()


@pytest_asyncio.fixture(autouse=True)
def isolate_upload_dir(tmp_path, monkeypatch):
    """Route uploads to a per-test tmp dir so the suite never writes into
    the real uploads/ folder or leaves files behind.

    `from src.constants.env import UPLOAD_DIR` binds an independent name in
    every module that does it, so patching src.constants.env.UPLOAD_DIR
    alone would miss all of them. Each importer -- the write path, the
    download endpoints, and this test module's own on-disk assertions --
    is patched individually.
    """
    monkeypatch.setattr("src.crud.request_file.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr("src.controllers.request_file.UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr("test_request_file.UPLOAD_DIR", str(tmp_path), raising=False)


@pytest_asyncio.fixture
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    """AsyncClient wired to the same session the test uses, so a request the
    test makes and a query the test runs see the same uncommitted data."""

    async def _override_get_session() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_session] = _override_get_session
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def admin_client(
    client: AsyncClient, db_session: AsyncSession
) -> AsyncGenerator[AsyncClient, None]:
    """A client authenticated as an administrator.

    Most user endpoints are administrator-or-self, so a test that manages
    other people's accounts needs one. The row is created through the session
    the test already uses, so it disappears with the rollback.
    """
    administrator = Administrator(
        first_name="Test",
        last_name="Administrator",
        email="test-administrator@example.com",
        password_hash=hash_password("test-password-123"),
    )
    db_session.add(administrator)
    await db_session.flush()

    token = create_access_token(administrator.id, Role.ADMINISTRATOR)
    client.headers["Authorization"] = f"Bearer {token}"
    yield client


@pytest_asyncio.fixture
async def department(db_session: AsyncSession) -> Department:
    """A department for tests that need a request routed somewhere, or a
    staff member scoped to it."""
    dept = Department(name="Test Department", is_active=True)
    db_session.add(dept)
    await db_session.flush()
    return dept


@pytest_asyncio.fixture
async def staff_client(
    client: AsyncClient, db_session: AsyncSession, department: Department
) -> AsyncGenerator[AsyncClient, None]:
    """A client authenticated as a department staff member, scoped to
    `department`.

    Staff-only visibility (RequestCRUD._visibility_conditions) is keyed off
    which department the caller's own DepartmentStaff row belongs to, so
    tests that need "sees only their own department's rows" behavior use
    this instead of admin_client.
    """
    staff = DepartmentStaff(
        department_id=department.id,
        first_name="Test",
        last_name="Staff",
        email="test-staff@example.com",
        password_hash=hash_password("test-password-123"),
    )
    db_session.add(staff)
    await db_session.flush()

    token = create_access_token(staff.id, Role.STAFF)
    client.headers["Authorization"] = f"Bearer {token}"
    yield client


@pytest_asyncio.fixture
def valid_png_bytes() -> bytes:
    """A minimal but real 1x1 PNG, valid enough for filetype.guess() to
    recognize as image/png."""
    import base64

    return base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
        "+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )


@pytest_asyncio.fixture
async def guest_request(db_session: AsyncSession) -> RequestResponse:
    """A request filed by a guest (no account), for tests that attach files
    to it through the tracking-code flow.

    guest_name plus description is the minimum RequestCreate accepts without
    a user_id -- create_request rejects a guest row that has neither
    guest_name nor guest_email to reach them at.
    """
    request_in = RequestCreate(
        guest_name="Test Guest",
        guest_email="test-guest@example.com",
        description="A guest-filed request, for file-upload tests.",
    )
    return await RequestCRUD.create_request(request_in, db_session)
