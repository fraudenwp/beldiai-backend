"""Tracking-code generation for guest-visible request lookups.

Independent from src/utils/identifier.py: that module mints internal
primary keys (UUIDv7, time-ordered, never shown to a citizen). This one
mints the short, human-facing code a citizen uses to check a request's
status without an account — it has no ordering requirement, and it must
be hard to guess, since knowing it is the only "credential" needed to
look up someone else's (possibly anonymous) request.
"""

import secrets

_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_CODE_LENGTH = 16


def generate_tracking_code() -> str:
    """Return a fresh tracking code, e.g. 'TR-8F2K9QZL7C3RX92M'.

    Not guaranteed unique on its own - the caller (RequestCRUD.create_request)
    retries with a new code if the insert hits the unique-constraint conflict,
    rather than rejecting the citizen's request. See create_request for the
    retry loop.
    """

    body = "".join(secrets.choice(_ALPHABET) for _ in range(_CODE_LENGTH))
    return f"TR-{body}"
