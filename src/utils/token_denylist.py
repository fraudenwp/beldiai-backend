"""Refresh-token revocation (logout) via a Redis denylist.

Access tokens are never revoked -- they are short-lived, so on logout the
client is simply expected to discard them. Refresh tokens live much longer
(days), so a real logout has to make the token unusable to the *server*,
not just to the client that logged out.
"""

import redis.asyncio as redis

from src.constants.env import REDIS_AUTH_DENYLIST_URL

_client = redis.from_url(REDIS_AUTH_DENYLIST_URL)

_KEY_PREFIX = "revoked-refresh:"


async def revoke_refresh_token(token: str, ttl_seconds: int) -> None:
    """Mark a refresh token unusable for the rest of its natural lifetime.

    ttl_seconds should be the token's *remaining* lifetime (its exp minus
    now), not its full original lifetime -- there's no reason to keep a
    denylist entry alive past the point the token would have expired anyway.
    """
    if ttl_seconds <= 0:
        return  # already expired on its own; nothing to revoke
    await _client.set(f"{_KEY_PREFIX}{token}", "1", ex=ttl_seconds)


async def is_refresh_token_revoked(token: str) -> bool:
    return await _client.exists(f"{_KEY_PREFIX}{token}") == 1
