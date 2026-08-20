"""Shared base for the per-table response models."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict


class ResponseBase(BaseModel):
    """Identity and audit fields every response carries.

    `from_attributes` lets these be validated straight off a SQLModel row.
    `deleted_at` is deliberately absent: soft-deleted rows are filtered out
    before they ever reach a response, so the column is an internal concern.
    """

    model_config = ConfigDict(from_attributes=True)

    id: str
    created_at: datetime
    updated_at: Optional[datetime] = None
