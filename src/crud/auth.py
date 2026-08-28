"""Data access layer: authentication against the three identity tables."""

from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import select
from starlette import status

from src.constants.role import Role
from src.models.categories.basemodels.response.auth import TokenResponse
from src.models.categories.sqlmodels.administrator import Administrator
from src.models.categories.sqlmodels.department_staff import DepartmentStaff
from src.models.categories.sqlmodels.user import User
from src.utils.password import verify_password
from src.utils.token import (
    TokenExpiredError,
    TokenInvalidError,
    create_access_token,
    create_refresh_token,
    decode_token,
)
from src.utils.token_denylist import is_refresh_token_revoked, revoke_refresh_token

# Checked in this order: an elevated-privilege account must never be
# shadowed by a citizen self-registration that happens to share an email.
_LOGIN_TABLES = (
    (Administrator, Role.ADMINISTRATOR),
    (DepartmentStaff, Role.STAFF),
    (User, Role.CITIZEN),
)

_ROLE_MODELS = {
    Role.ADMINISTRATOR: Administrator,
    Role.STAFF: DepartmentStaff,
    Role.CITIZEN: User,
}


class AuthCRUD:
    @staticmethod
    async def login(email: str, password: str, db: AsyncSession) -> TokenResponse:
        """Check email/password against every identity table in priority order.

        Whether the email doesn't exist or the password is wrong, the caller
        gets the same generic failure -- neither reveals which is true.
        """
        for model, role in _LOGIN_TABLES:
            stmt = select(model).where(model.email == email, model.deleted_at.is_(None))
            account = (await db.execute(stmt)).scalars().one_or_none()
            if account is not None:
                if account.is_active and verify_password(
                    password, account.password_hash
                ):
                    access_token = create_access_token(account.id, role)
                    refresh_token = create_refresh_token(account.id, role)
                    return TokenResponse(
                        access_token=access_token, refresh_token=refresh_token
                    )
                break  # email matched this table; wrong password or inactive

        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid-credentials")

    @staticmethod
    async def refresh(token: str, db: AsyncSession) -> TokenResponse:
        """Issue a new access token. The refresh token itself is not rotated."""
        if await is_refresh_token_revoked(token):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "token-invalid")

        try:
            payload = decode_token(token, "refresh")
        except TokenExpiredError as error:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED, "token-expired"
            ) from error
        except TokenInvalidError as error:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED, "token-invalid"
            ) from error

        role = Role(payload["role"])
        model = _ROLE_MODELS[role]
        stmt = select(model).where(
            model.id == payload["sub"], model.deleted_at.is_(None)
        )
        account = (await db.execute(stmt)).scalars().one_or_none()
        if account is None or not account.is_active:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "token-invalid")

        access_token = create_access_token(account.id, role)
        return TokenResponse(access_token=access_token)

    @staticmethod
    async def logout(token: str) -> None:
        """Revoke the refresh token so it can't be used to mint new access tokens."""
        try:
            payload = decode_token(token, "refresh")
        except TokenExpiredError:
            return  # already unusable, nothing to revoke
        except TokenInvalidError as error:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED, "token-invalid"
            ) from error

        remaining = payload["exp"] - int(datetime.now(timezone.utc).timestamp())
        await revoke_refresh_token(token, remaining)
