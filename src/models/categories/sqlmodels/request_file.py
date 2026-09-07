from typing import TYPE_CHECKING, Optional

from sqlalchemy import Column, ForeignKey
from sqlmodel import Field, Relationship, SQLModel

from src.models.categories.sqlmodels.base import TableBase

if TYPE_CHECKING:
    from src.models.categories.sqlmodels.request import Request


class RequestFileBase(SQLModel):
    """Fields shared by the table model and the create/update schemas."""

    request_id: str
    file_type: str = Field(max_length=50)
    file_path: str = Field(max_length=500)
    original_filename: str = Field(max_length=255)


class RequestFile(RequestFileBase, TableBase, table=True):
    """Photo, video or document attached to a request."""

    request_id: str = Field(
        sa_column=Column(
            ForeignKey("request.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    file_type: str = Field(max_length=50, nullable=False)
    file_path: str = Field(max_length=500, nullable=False)
    original_filename: str = Field(max_length=255, nullable=False)

    request: "Request" = Relationship(
        back_populates="files",
        sa_relationship_kwargs=dict(lazy="noload"),
    )


class RequestFileCreate(RequestFileBase):
    """Internal payload the crud layer builds after validating and saving the
    file to disk. Not the HTTP request body -- the client sends a raw upload
    (multipart), never file_path/file_type/original_filename directly, since
    those are determined server-side from the file's real content.
    """


class RequestFileUpdate(SQLModel):
    """Request body for a partial update; unset fields are left untouched."""

    file_type: Optional[str] = Field(default=None, max_length=50)
    file_path: Optional[str] = Field(default=None, max_length=500)
    original_filename: Optional[str] = Field(default=None, max_length=255)
