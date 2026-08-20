from typing import TYPE_CHECKING, List, Optional

from sqlmodel import Field, Relationship, SQLModel

from src.models.categories.sqlmodels.base import TableBase

if TYPE_CHECKING:
    from src.models.categories.sqlmodels.department_staff import DepartmentStaff
    from src.models.categories.sqlmodels.request import Request


class DepartmentBase(SQLModel):
    """Fields shared by the table model and the create/update schemas."""

    name: str = Field(max_length=100)
    description: Optional[str] = Field(default=None, max_length=500)
    is_active: bool = Field(default=True)


class Department(DepartmentBase, TableBase, table=True):
    """Municipal unit a request gets routed to."""

    name: str = Field(max_length=100, unique=True, index=True, nullable=False)
    description: Optional[str] = Field(default=None, max_length=500, nullable=True)
    is_active: bool = Field(default=True, nullable=False)

    staff: List["DepartmentStaff"] = Relationship(
        back_populates="department",
        sa_relationship_kwargs=dict(lazy="noload"),
    )
    requests: List["Request"] = Relationship(
        back_populates="department",
        sa_relationship_kwargs=dict(lazy="noload"),
    )


class DepartmentCreate(DepartmentBase):
    """Request body for creating a department."""


class DepartmentUpdate(SQLModel):
    """Request body for a partial update; unset fields are left untouched."""

    name: Optional[str] = Field(default=None, max_length=100)
    description: Optional[str] = Field(default=None, max_length=500)
    is_active: Optional[bool] = Field(default=None)
