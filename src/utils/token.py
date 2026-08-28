"""JWT access/refresh token creation and verification.

HS256 (a single shared secret) rather than an asymmetric algorithm: this
service is both the issuer and the only verifier, so there's no need for
a public/private keypair -- that complexity only pays off when a *different*
service has to verify tokens without holding the signing secret.

Payload carries only what authorization needs to make a decision: who
(sub), what role, and a token type (access/refresh) so one can't be
replayed as the other. No password, password hash or personal data ever
goes in a token -- it's base64, not encryption, and readable by anyone
who has it.
"""

from datetime import datetime, timedelta, timezone

import jwt

from src.constants.env import (
    ACCESS_TOKEN_EXPIRE_MINUTES,
    JWT_ALGORITHM,
    JWT_SECRET_KEY,
    REFRESH_TOKEN_EXPIRE_DAYS,
)
from src.constants.role import Role


class TokenError(Exception):
    """Base for every token failure the caller needs to distinguish."""


class TokenExpiredError(TokenError):
    pass


class TokenInvalidError(TokenError):
    """Bad signature, malformed token, or wrong token type for the use site."""


def _create_token(
    subject: str, role: Role, token_type: str, expires_delta: timedelta
) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": subject,
        "role": role.value,
        "type": token_type,
        "iat": now,
        "exp": now + expires_delta,
    }
    return jwt.encode(payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)


def create_access_token(subject: str, role: Role) -> str:
    return _create_token(
        subject, role, "access", timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    )


def create_refresh_token(subject: str, role: Role) -> str:
    return _create_token(
        subject, role, "refresh", timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)
    )


def decode_token(token: str, expected_type: str) -> dict:
    """Verify signature and expiry, then check it's the type the caller expects.

    Raises TokenExpiredError / TokenInvalidError rather than returning None,
    so a caller can't forget to check a falsy result and fall through to
    treating an invalid token as valid.
    """
    try:
        payload = jwt.decode(token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError as error:
        raise TokenExpiredError("token-expired") from error
    except jwt.InvalidTokenError as error:
        raise TokenInvalidError("token-invalid") from error

    if payload.get("type") != expected_type:
        raise TokenInvalidError("token-invalid")

    return payload
