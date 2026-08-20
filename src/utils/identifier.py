"""Primary key generation.

UUIDv7 (RFC 9562) instead of UUIDv4: the leading 48 bits are a Unix
millisecond timestamp, so generated keys are time-ordered. That keeps B-tree
index inserts append-only rather than scattering them across random leaf
pages, and it makes `ORDER BY id` a usable creation-order sort.

`uuid.uuid7()` only exists from Python 3.14; the runtime image is 3.12, so the
`uuid-utils` backport supplies it.
"""

from uuid_utils import uuid7


def uuid7_str() -> str:
    """Return a fresh UUIDv7 as its canonical 36-character string form."""
    return str(uuid7())
