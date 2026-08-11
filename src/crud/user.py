"""Data access layer: async database operations for the users table."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.basemodels.user import UserCreate, UserUpdate
from src.models.sqlmodels.user import User


async def get(db: AsyncSession, user_id: int) -> User | None:
    return await db.get(User, user_id)


async def get_by_username(db: AsyncSession, username: str) -> User | None:
    result = await db.execute(select(User).where(User.username == username))
    return result.scalar_one_or_none()


async def get_by_email(db: AsyncSession, email: str) -> User | None:
    result = await db.execute(select(User).where(User.email == email))
    return result.scalar_one_or_none()


async def get_multiple(db: AsyncSession, skip: int = 0, limit: int = 100) -> list[User]:
    stmt = select(User).order_by(User.id).offset(skip).limit(limit)
    result = await db.execute(stmt)
    return list(result.scalars())


async def create(db: AsyncSession, data: UserCreate) -> User:
    user = User(**data.model_dump())
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def update(db: AsyncSession, user: User, data: UserUpdate) -> User:
    # exclude_unset keeps PATCH semantics: only provided fields are written
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(user, field, value)
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def delete(db: AsyncSession, user: User) -> None:
    await db.delete(user)
    await db.commit()
