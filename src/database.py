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
