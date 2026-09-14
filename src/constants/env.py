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

# Municipality name shown in a generated petition's salutation
# ("{BELEDIYE_ADI} BAŞKANLIĞINA"). Not hardcoded: this backend serves
# whichever municipality deploys it.
BELEDIYE_ADI = os.getenv("BELEDIYE_ADI", "Örnek Belediyesi")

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

# Where uploaded request files (photos, videos, PDFs) are written on disk.
# Kept as a bare directory name so file_path in the database never encodes
# where it's stored -- moving to S3 later only means changing this base path.
UPLOAD_DIR = os.getenv("UPLOAD_DIR", "uploads")

# MIME types accepted for request file uploads, verified against the file's
# actual content (not its extension or client-supplied Content-Type).
# HEIC is intentionally excluded: browser preview support is inconsistent.
ALLOWED_FILE_TYPES = [
    mime.strip()
    for mime in os.getenv(
        "ALLOWED_FILE_TYPES",
        "image/jpeg,image/png,image/webp,video/mp4,video/quicktime,application/pdf",
    ).split(",")
    if mime.strip()
]

# Upload size ceiling in megabytes. Enforced before the body is fully read,
# not after -- see RequestFileCRUD.
MAX_FILE_SIZE_MB = int(os.getenv("MAX_FILE_SIZE_MB", "10"))

# The hard cap the ASGI layer enforces before a body is read. Larger than
# MAX_FILE_SIZE_MB because a multipart body carries boundaries, headers and
# the other form fields on top of the file itself -- a file exactly at the
# file limit must not be rejected for its envelope. The per-file limit is
# still what decides whether an upload is accepted.
MAX_REQUEST_BODY_BYTES = (MAX_FILE_SIZE_MB + 2) * 1024 * 1024


# SMTP server settings for citizen notifications (Mailpit in development, real SMTP in production)
SMTP_HOST = os.getenv(
    "SMTP_HOST", "mailpit" if ENVIRONMENT == "development" else "localhost"
)
SMTP_PORT = int(os.getenv("SMTP_PORT", "1025"))
SMTP_USERNAME = os.getenv("SMTP_USERNAME", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM_EMAIL = os.getenv("SMTP_FROM_EMAIL", "noreply@beldi.ai")
SMTP_FROM_NAME = os.getenv("SMTP_FROM_NAME", "BeldiAI")
SMTP_USE_TLS = os.getenv("SMTP_USE_TLS", "false").lower() in ("true", "1", "yes")
SMTP_USE_SSL = os.getenv("SMTP_USE_SSL", "false").lower() in ("true", "1", "yes")

# Model LLMClassifier (src/services/llm_classifier.py, issue #20 LLM
# classification option) calls. Defaults to Haiku -- the cheapest current
# Claude model -- so that using a pricier model is always a deliberate env
# change, never an accident. ANTHROPIC_API_KEY itself is not read here:
# anthropic.Anthropic() resolves it from the environment on its own.
ANTHROPIC_CLASSIFIER_MODEL = os.getenv("ANTHROPIC_CLASSIFIER_MODEL", "claude-haiku-4-5")

# Timeout (seconds) for LLMClassifier's Anthropic API calls. The SDK's own
# default is 10 minutes plus automatic retries on top -- fine for an
# interactive script, but a classification call running inside a Taskiq
# task must fail fast instead of tying up a worker that long.
ANTHROPIC_REQUEST_TIMEOUT_SECONDS = float(
    os.getenv("ANTHROPIC_REQUEST_TIMEOUT_SECONDS", "30")
)

# Retries LLMClassifier's Anthropic client makes on a transient failure
# (connection error, 429, 5xx) before giving up and abstaining. Set explicitly
# next to the timeout because together they bound one classification call:
# timeout x (retries + 1), plus the SDK's backoff between attempts.
ANTHROPIC_MAX_RETRIES = int(os.getenv("ANTHROPIC_MAX_RETRIES", "2"))
