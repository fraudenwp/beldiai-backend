"""Environment-derived configuration.

Redis is split across databases on one instance rather than run as several
instances: the broker stream, the delayed-retry schedule and task results have
very different lifetimes, and keeping them apart means flushing one never takes
the others with it.
"""

import os

REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379")

# Live task stream the worker consumes
REDIS_BROKER_URL = f"{REDIS_URL}/0"
# Cron and delayed-retry dispatches, written by the scheduler
REDIS_BROKER_SCHEDULE_URL = f"{REDIS_URL}/1"
# Schedule source: pending entries SmartRetryMiddleware writes for backoff
REDIS_SCHEDULE_SOURCE_URL = f"{REDIS_URL}/2"
# Task return values, short-lived
REDIS_RESULT_BACKEND_URL = f"{REDIS_URL}/3"

# Revoked refresh tokens (logout), kept on its own DB so flushing it never
# touches the Taskiq broker/schedule/result data sharing the same instance.
REDIS_AUTH_DENYLIST_URL = f"{REDIS_URL}/4"

# Set by docker compose per service: web | worker | scheduler
COMMAND = os.getenv("COMMAND", "web")

# Browser origins allowed to call this API. Comma-separated, because a
# deployment usually has more than one (apex + www, or staging + preview).
# The dev default matches `next dev`; production must set the real origins.
CORS_ALLOW_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CORS_ALLOW_ORIGINS", "http://localhost:3000").split(",")
    if origin.strip()
]

# JWT signing.
#
# The dev fallback below is committed, so it is public: anyone who can read
# this repository can mint a token with any id and any role. That is fine on
# a laptop and fatal in production, and "we will remember to set the env var"
# is not a control -- so outside development the process refuses to start
# without a real key rather than quietly signing with the public one.
ENVIRONMENT = os.getenv("ENV", "development")
_DEV_JWT_SECRET_KEY = "dev-only-insecure-key-change-me-please"
JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "")

if not JWT_SECRET_KEY:
    if ENVIRONMENT == "development":
        JWT_SECRET_KEY = _DEV_JWT_SECRET_KEY
    else:
        raise RuntimeError(
            "JWT_SECRET_KEY must be set when ENV is not 'development'. "
            'Generate one with: python -c "import secrets; print(secrets.token_urlsafe(64))"'
        )
JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "30"))
REFRESH_TOKEN_EXPIRE_DAYS = int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", "7"))
