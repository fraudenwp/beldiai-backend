from enum import Enum


class Role(str, Enum):
    """Which identity table a token's subject was authenticated against."""

    CITIZEN = "citizen"
    STAFF = "staff"
    ADMINISTRATOR = "administrator"
