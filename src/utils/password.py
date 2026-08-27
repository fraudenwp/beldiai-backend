"""Password hashing for citizen, staff and administrator accounts.

Argon2id (via argon2-cffi) rather than bcrypt: it is the current OWASP
recommendation and the Password Hashing Competition winner, and unlike
bcrypt it costs memory as well as time, which makes GPU/ASIC-accelerated
cracking attempts far more expensive.
"""

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    """Return an argon2id hash string, safe to store in password_hash."""
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Check a plaintext password against a stored hash.

    Never raises on a wrong password -- callers should treat False the
    same way regardless of *why* verification failed, so a bad hash isn't
    distinguishable from a bad password (see the login endpoint's
    "generic invalid-credentials" requirement).
    """
    try:
        return _hasher.verify(password_hash, password)
    except VerifyMismatchError:
        return False
