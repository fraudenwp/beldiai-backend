"""Data access layer: async database operations for the user table."""

from datetime import datetime
from typing import List, Optional

from fastapi import HTTPException
from pydantic import TypeAdapter
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func, insert, select, update
from starlette import status

from src.models.categories.basemodels.for_sqlmodels.user import UserResponse
from src.models.categories.basemodels.response.user import UsersResponse
from src.models.categories.sqlmodels.user import User, UserCreate, UserUpdate

_USER_LIST_ADAPTER = TypeAdapter(List[UserResponse])

# Maps the unique index that rejected an insert to the i18n key the client shows
_CONFLICT_DETAILS = {
    "ix_user_username": "username-already-exists",
    "ix_user_email": "email-already-exists",
}


def _conflict_detail(error: IntegrityError) -> str:
    """Turn a unique-violation into the i18n key for the offending column."""
    constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
    return _CONFLICT_DETAILS.get(constraint, "user-already-exists")


class UserCRUD:
    """Every read filters out soft-deleted rows; deletes only stamp deleted_at."""

    @staticmethod
    async def read_user(user_id: str, db: AsyncSession) -> Optional[UserResponse]:
        stmt = select(User).where(User.id == user_id, User.deleted_at.is_(None))
        result = await db.execute(stmt)
        user = result.scalars().one_or_none()
        return UserResponse.model_validate(user) if user is not None else None

    @staticmethod
    async def read_user_by_username(
        username: str, db: AsyncSession
    ) -> Optional[UserResponse]:
        stmt = select(User).where(User.username == username, User.deleted_at.is_(None))
        result = await db.execute(stmt)
        user = result.scalars().one_or_none()
        return UserResponse.model_validate(user) if user is not None else None

    @staticmethod
    async def read_user_by_email(
        email: str, db: AsyncSession
    ) -> Optional[UserResponse]:
        stmt = select(User).where(User.email == email, User.deleted_at.is_(None))
        result = await db.execute(stmt)
        user = result.scalars().one_or_none()
        return UserResponse.model_validate(user) if user is not None else None

    @staticmethod
    async def read_users(skip: int, limit: int, db: AsyncSession) -> UsersResponse:
        """Page through users. An empty page is a 200 with an empty list."""
        total_stmt = (
            select(func.count()).select_from(User).where(User.deleted_at.is_(None))
        )
        total = (await db.execute(total_stmt)).scalar() or 0

        # UUIDv7 keys sort by creation time, so the primary key index alone
        # gives a stable, chronological page without touching created_at.
        stmt = (
            select(User)
            .where(User.deleted_at.is_(None))
            .order_by(User.id)
            .offset(skip)
            .limit(limit)
        )
        result = await db.execute(stmt)
        users = _USER_LIST_ADAPTER.validate_python(result.scalars().all())
        return UsersResponse(total=total, users=users)

    @staticmethod
    async def create_user(data: UserCreate, db: AsyncSession) -> UserResponse:
        """Let the unique indexes arbitrate: a pre-check would still race."""
        stmt = insert(User).values(**data.model_dump()).returning(User)
        try:
            result = await db.execute(stmt)
            user = result.scalars().one()
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise HTTPException(
                status.HTTP_409_CONFLICT, _conflict_detail(error)
            ) from error
        return UserResponse.model_validate(user)

    @staticmethod
    async def update_user(
        user_id: str, data: UserUpdate, db: AsyncSession
    ) -> Optional[UserResponse]:
        # exclude_unset keeps PATCH semantics: only provided fields are written
        payload = data.model_dump(exclude_unset=True)
        if not payload:
            return await UserCRUD.read_user(user_id, db)

        stmt = (
            update(User)
            .where(User.id == user_id, User.deleted_at.is_(None))
            .values(**payload)
            .returning(User)
        )
        try:
            result = await db.execute(stmt)
            user = result.scalars().one_or_none()
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise HTTPException(
                status.HTTP_409_CONFLICT, _conflict_detail(error)
            ) from error
        return UserResponse.model_validate(user) if user is not None else None

    @staticmethod
    async def delete_user(user_id: str, db: AsyncSession) -> bool:
        """Soft delete. Returns False when the row is missing or already gone."""
        stmt = (
            update(User)
            .where(User.id == user_id, User.deleted_at.is_(None))
            .values(deleted_at=datetime.now())
            .returning(User.id)
        )
        result = await db.execute(stmt)
        deleted_id = result.scalar()
        await db.commit()
        return deleted_id is not None
