"""Tracking-code generation for guest-visible request lookups.

Independent from src/utils/identifier.py: that module mints internal
primary keys (UUIDv7, time-ordered, never shown to a citizen). This one
mints the short, human-facing code a citizen uses to check a request's
status without an account — it has no ordering requirement, and it must
be hard to guess, since knowing it is the only "credential" needed to
look up someone else's (possibly anonymous) request.
"""

import secrets

# I/O/0/1 are left out: this code gets read off a screen and typed back in,
# and those four are the pairs people confuse.
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

# 10 characters over a 32-symbol alphabet is 32**10 ~= 1.1e15 codes. At ten
# million requests that is a ~4% chance of a single collision across the whole
# lifetime of the system -- rare enough to never inconvenience anyone, common
# enough that create_request's retry is a path that can actually be taken
# rather than dead code. Going longer would push the retry into fiction and
# make the code unpleasant to dictate over the phone.
_CODE_LENGTH = 10


def generate_tracking_code() -> str:
    """Return a fresh tracking code, e.g. 'TR-8F2K9QZL7C'.

    Not guaranteed unique on its own - the caller (RequestCRUD.create_request)
    retries with a new code if the insert hits the unique-constraint conflict,
    rather than rejecting the citizen's request. See create_request for the
    retry loop.
    """

    body = "".join(secrets.choice(_ALPHABET) for _ in range(_CODE_LENGTH))
    return f"TR-{body}"
