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
