from typing import TYPE_CHECKING, Optional

from sqlalchemy import Column, ForeignKey
from sqlmodel import Field, Relationship, SQLModel

from src.models.categories.sqlmodels.base import TableBase

if TYPE_CHECKING:
    from src.models.categories.sqlmodels.request import Request


class PetitionBase(SQLModel):
    """Fields shared by the table model and the create/update schemas."""

    request_id: str
    content: str


class Petition(PetitionBase, TableBase, table=True):
    """Formal petition text generated from a request's free-form description.

    One per request: the unique index on `request_id` enforces that.
    """

    request_id: str = Field(
        sa_column=Column(
            ForeignKey("request.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
            index=True,
        ),
    )
    content: str = Field(nullable=False)

    request: "Request" = Relationship(
        back_populates="petition",
        sa_relationship_kwargs=dict(lazy="noload"),
    )


class PetitionCreate(PetitionBase):
    """Request body for creating a petition."""


class PetitionUpdate(SQLModel):
    """Request body for a partial update; unset fields are left untouched."""

    content: Optional[str] = Field(default=None)
