"""Pytest fixtures for BeldiAI backend tests.

Tests run against their own database, never the one DATABASE_URL points at:
the suite calls create_all and writes rows, and doing that to a developer's
working database would quietly destroy whatever they had in it. Override
TEST_DATABASE_URL to point somewhere else.

Each test runs inside a transaction that is rolled back afterwards, so tests
cannot see each other's rows and order never matters.
"""

import os
from collections.abc import AsyncGenerator

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel

import src.models.categories.sqlmodels  # noqa: F401
from src.database import get_session
from src.main import app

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
