"""Resolves the caller from their access token, and expresses per-role access.

Two distinct dependencies, by design:

``get_current_user``
    Requires a valid, non-expired access token. Missing, malformed or
    expired -> 401. This is the only place that decides "who is asking".

``require_role(*roles)``
    Built on top of get_current_user. A valid token from a role not in
    ``roles`` -> 403. Controllers spell out which roles an endpoint accepts
    directly in the Depends() call, so the answer is visible at the route
    definition rather than buried in an if-chain inside the handler.

HTTPBearer's own auto_error raises 403 when the Authorization header is
simply missing, which would collapse "no token" and "wrong role" into the
same status code. auto_error=False here, with the 401 raised explicitly,
keeps them distinct.
"""

from typing import Optional

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from starlette import status

from src.constants.role import Role
from src.utils.token import TokenExpiredError, TokenInvalidError, decode_token

_bearer_scheme = HTTPBearer(auto_error=False)


class CurrentUser(BaseModel):
    """The identity and role carried by a verified access token."""

    id: str
    role: Role


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
) -> CurrentUser:
    if credentials is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "unauthenticated")

    try:
        payload = decode_token(credentials.credentials, "access")
    except TokenExpiredError as error:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "token-expired") from error
    except TokenInvalidError as error:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "token-invalid") from error

    return CurrentUser(id=payload["sub"], role=Role(payload["role"]))


def require_role(*allowed_roles: Role):
    """Build a dependency that only lets the given roles through.

    Usage: Depends(require_role(Role.ADMINISTRATOR, Role.STAFF))
    """

    async def _check(
        current_user: CurrentUser = Depends(get_current_user),
    ) -> CurrentUser:
        if current_user.role not in allowed_roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "insufficient-role")
        return current_user

    return _check


def require_self_or_administrator(path_param: str):
    """Build a dependency letting the owner of a row, or any administrator, in.

    `path_param` names the path parameter carrying the row's id, which is
    compared against the caller's own id. Staff get nothing here: another
    citizen's account is not theirs to read or edit.

    Refuses with 404 rather than 403, because a 403 would confirm that the id
    belongs to a real account -- exactly what someone enumerating ids wants.
    """

    async def _check(
        request: Request,
        current_user: CurrentUser = Depends(get_current_user),
    ) -> CurrentUser:
        if current_user.role == Role.ADMINISTRATOR:
            return current_user
        if request.path_params.get(path_param) == current_user.id:
            return current_user
        raise HTTPException(status.HTTP_404_NOT_FOUND, "user-not-found")

    return _check
