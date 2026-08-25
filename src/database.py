import os
from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# In dev this points at the compose db container; in prod it is
# injected from the environment (.env) and targets the external database.
# The psycopg driver serves both sync and async, so the URL needs no scheme change.
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg://beldi:beldi@localhost:5432/beldi",
)

engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)

SessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    autoflush=False,
    # Keep attributes readable after commit so responses can be serialized
    expire_on_commit=False,
)


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async with SessionLocal() as session:
        yield session


async def get_task_session() -> AsyncGenerator[AsyncSession, None]:
    """Session for Taskiq tasks.

    Separate from get_session because a task's lifetime is not a request's: it
    is not tied to a response, and holding a connection for the whole run would
    keep it checked out far longer than an endpoint ever does.
    """
    async with SessionLocal() as session:
        yield session
