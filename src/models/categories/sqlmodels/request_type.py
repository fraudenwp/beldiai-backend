from typing import TYPE_CHECKING, List, Optional

from sqlmodel import Field, Relationship, SQLModel

from src.models.categories.sqlmodels.base import TableBase

if TYPE_CHECKING:
    from src.models.categories.sqlmodels.request import Request


class RequestTypeBase(SQLModel):
    """Fields shared by the table model and the create/update schemas."""

    name: str = Field(max_length=100)


class RequestType(RequestTypeBase, TableBase, table=True):
    """What kind of submission this is: complaint, request, suggestion."""

    name: str = Field(max_length=100, unique=True, index=True, nullable=False)

    requests: List["Request"] = Relationship(
        back_populates="request_type",
        sa_relationship_kwargs=dict(lazy="noload"),
    )


class RequestTypeCreate(RequestTypeBase):
    """Request body for creating a request type."""


class RequestTypeUpdate(SQLModel):
    """Request body for a partial update; unset fields are left untouched."""

    name: Optional[str] = Field(default=None, max_length=100)
