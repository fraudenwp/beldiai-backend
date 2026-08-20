"""Columns carried by every table."""

from datetime import datetime
from typing import Optional

from sqlmodel import Field, SQLModel

from src.utils.identifier import uuid7_str


class TableBase(SQLModel):
    """Identity and audit columns shared by all `table=True` models.

    Kept out of the per-entity `*Base` classes on purpose: those are inherited
    by the Create/Update schemas, which must not accept an id or timestamps
    from the client.

    `deleted_at` marks soft deletion — rows are never physically removed, so
    every read filters on `deleted_at IS NULL`. Both it and `created_at` are
    indexed because they appear in the where/order-by clause of essentially
    every query.
    """

    id: str = Field(default_factory=uuid7_str, primary_key=True)
    created_at: datetime = Field(default_factory=datetime.now, index=True)
    updated_at: Optional[datetime] = Field(
        default=None, sa_column_kwargs=dict(onupdate=datetime.now)
    )
    deleted_at: Optional[datetime] = Field(default=None, index=True)
