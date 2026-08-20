"""Envelopes returned by endpoints that have no entity to hand back."""

from pydantic import BaseModel


class MessageResponse(BaseModel):
    """Outcome of a write that returns no entity.

    `message` is an i18n key, not prose: lowercase and hyphen-separated, so the
    client picks the translation.
    """

    message: str
