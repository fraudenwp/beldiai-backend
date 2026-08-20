from typing import TYPE_CHECKING, List, Optional

from sqlmodel import Field, Relationship, SQLModel

from src.models.categories.sqlmodels.base import TableBase

if TYPE_CHECKING:
    from src.models.categories.sqlmodels.request import Request


class RequestCategoryBase(SQLModel):
    """Fields shared by the table model and the create/update schemas."""

    name: str = Field(max_length=100)


class RequestCategory(RequestCategoryBase, TableBase, table=True):
    """Subject bucket a request is classified into: street lighting, water..."""

    name: str = Field(max_length=100, unique=True, index=True, nullable=False)

    requests: List["Request"] = Relationship(
        back_populates="request_category",
        sa_relationship_kwargs=dict(lazy="noload"),
    )


class RequestCategoryCreate(RequestCategoryBase):
    """Request body for creating a request category."""


class RequestCategoryUpdate(SQLModel):
    """Request body for a partial update; unset fields are left untouched."""

    name: Optional[str] = Field(default=None, max_length=100)
