from typing import Optional

from pydantic import BaseModel


class TokenResponse(BaseModel):
    """Issued on login (with both tokens) and on refresh (access_token only)."""

    access_token: str
    refresh_token: Optional[str] = None
    token_type: str = "bearer"
