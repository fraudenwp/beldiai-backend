"""Shared base for the per-table response models."""

from typing import Optional

from pydantic import BaseModel, ConfigDict

from src.utils.timestamps import UtcDatetime


class ResponseBase(BaseModel):
    """Identity and audit fields every response carries.

    `from_attributes` lets these be validated straight off a SQLModel row.
    `deleted_at` is deliberately absent: soft-deleted rows are filtered out
    before they ever reach a response, so the column is an internal concern.
    Timestamps go out labelled as UTC (see src/utils/timestamps.py).
    """

    model_config = ConfigDict(from_attributes=True)

    id: str
    created_at: UtcDatetime
    updated_at: Optional[UtcDatetime] = None
