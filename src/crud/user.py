"""Data access layer: async database operations for the user table."""

from datetime import datetime
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func, insert, select, update
from starlette import status

from src.models.categories.basemodels.for_sqlmodels.user import UserResponse
from src.models.categories.basemodels.response.user import UsersResponse
from src.models.categories.sqlmodels.user import User, UserCreate, UserUpdate

# Maps the unique index that rejected a write to the i18n key the client shows
_CONFLICT_DETAILS = {
    "ix_user_username": "username-already-exists",
    "ix_user_email": "email-already-exists",
}


def _conflict(error: IntegrityError) -> HTTPException:
    """Name the column whose unique index rejected the write."""
    constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
    if constraint in _CONFLICT_DETAILS:
        detail = _CONFLICT_DETAILS[constraint]
    else:
        err_msg = str(error).lower()
        if "ix_user_username" in err_msg or "user.username" in err_msg or "username" in err_msg:
            detail = "username-already-exists"
        elif "ix_user_email" in err_msg or "user.email" in err_msg or "email" in err_msg:
            detail = "email-already-exists"
        else:
            detail = "user-already-exists"
    return HTTPException(status.HTTP_409_CONFLICT, detail)


class UserCRUD:
    """Every read filters out soft-deleted rows; deletes only stamp deleted_at."""

    @staticmethod
    async def read_user(user_id: str, db: AsyncSession) -> Optional[UserResponse]:
        result = await db.execute(
            select(User).where(User.id == user_id, User.deleted_at.is_(None))
        )
        user = result.scalars().one_or_none()
        return UserResponse.model_validate(user) if user else None

    @staticmethod
    async def read_user_by_username(
        username: str, db: AsyncSession
    ) -> Optional[UserResponse]:
        result = await db.execute(
            select(User).where(User.username == username, User.deleted_at.is_(None))
        )
        user = result.scalars().one_or_none()
        return UserResponse.model_validate(user) if user else None

    @staticmethod
    async def read_user_by_email(
        email: str, db: AsyncSession
    ) -> Optional[UserResponse]:
        result = await db.execute(
            select(User).where(User.email == email, User.deleted_at.is_(None))
        )
        user = result.scalars().one_or_none()
        return UserResponse.model_validate(user) if user else None

    @staticmethod
    async def read_users(skip: int, limit: int, db: AsyncSession) -> UsersResponse:
        """Page through users. An empty page is a 200 with an empty list."""
        alive = User.deleted_at.is_(None)
        total = (
            await db.execute(select(func.count()).select_from(User).where(alive))
        ).scalar()

        # UUIDv7 keys sort by creation time, so the primary key index alone
        # gives a stable, chronological page without touching created_at.
        result = await db.execute(
            select(User).where(alive).order_by(User.id).offset(skip).limit(limit)
        )
        users = [UserResponse.model_validate(row) for row in result.scalars()]
        return UsersResponse(total=total, users=users)

    @staticmethod
    async def create_user(data: UserCreate, db: AsyncSession) -> UserResponse:
        """Let the unique indexes arbitrate: a pre-check would still race."""
        try:
            result = await db.execute(
                insert(User).values(**data.model_dump()).returning(User)
            )
            user = result.scalars().one()
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise _conflict(error) from error
        return UserResponse.model_validate(user)

    @staticmethod
    async def update_user(
        user_id: str, data: UserUpdate, db: AsyncSession
    ) -> Optional[UserResponse]:
        # exclude_unset keeps PATCH semantics: only provided fields are written
        payload = data.model_dump(exclude_unset=True)
        if not payload:
            return await UserCRUD.read_user(user_id, db)

        try:
            result = await db.execute(
                update(User)
                .where(User.id == user_id, User.deleted_at.is_(None))
                .values(**payload)
                .returning(User)
            )
            user = result.scalars().one_or_none()
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise _conflict(error) from error
        return UserResponse.model_validate(user) if user else None

    @staticmethod
    async def delete_user(user_id: str, db: AsyncSession) -> bool:
        """Soft delete. Returns False when the row is missing or already gone."""
        result = await db.execute(
            update(User)
            .where(User.id == user_id, User.deleted_at.is_(None))
            .values(deleted_at=datetime.now())
            .returning(User.id)
        )
        deleted = result.scalar() is not None
        await db.commit()
        return deleted
