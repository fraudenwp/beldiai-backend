"""Timestamp conventions shared by the API and citizen-facing text.

Timestamp columns are naive (see TableBase) and hold UTC: the containers
that write them run with TZ=UTC, pinned in the Dockerfile. A naive value
carries no zone, though, so a client parsing "2026-09-14T09:28:06" reads it
as its own local time -- three hours early in Turkey. Responses therefore
label stored values as UTC explicitly, and dates written for citizens are
taken in Turkish time.
"""

from datetime import date, datetime, timezone
from typing import Annotated
from zoneinfo import ZoneInfo

from pydantic import AfterValidator

TURKEY_TIMEZONE = ZoneInfo("Europe/Istanbul")


def _as_utc(value: datetime) -> datetime:
    """Label a naive stored timestamp as UTC; convert an aware one to UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


# A response field of this type serializes as "...Z", so every client parses
# the same instant no matter which zone it runs in.
UtcDatetime = Annotated[datetime, AfterValidator(_as_utc)]


def turkey_today() -> date:
    """The current calendar day on the municipality's clock."""
    return datetime.now(TURKEY_TIMEZONE).date()
