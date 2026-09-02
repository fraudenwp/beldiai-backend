from typing import TYPE_CHECKING, Optional

from sqlalchemy import Column, ForeignKey
from sqlmodel import Field, Relationship, SQLModel

from src.models.categories.sqlmodels.base import TableBase

if TYPE_CHECKING:
    from src.models.categories.sqlmodels.department import Department


class DepartmentStaffBase(SQLModel):
    """Fields shared by the table model and the create/update schemas."""

    department_id: str
    first_name: str = Field(max_length=100)
    last_name: str = Field(max_length=100)
    email: str = Field(max_length=255)
    phone: Optional[str] = Field(default=None, max_length=10)
    is_active: bool = Field(default=True)


class DepartmentStaff(DepartmentStaffBase, TableBase, table=True):
    """Employee of a single department; handles that department's requests."""

    department_id: str = Field(
        sa_column=Column(
            ForeignKey("department.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
    )
    first_name: str = Field(max_length=100, nullable=False)
    last_name: str = Field(max_length=100, nullable=False)
    email: str = Field(max_length=255, unique=True, index=True, nullable=False)
    phone: Optional[str] = Field(default=None, max_length=10, nullable=True)
    password_hash: str = Field(max_length=255, nullable=False)

    department: "Department" = Relationship(
        back_populates="staff",
        sa_relationship_kwargs=dict(lazy="selectin"),
    )


class DepartmentStaffCreate(DepartmentStaffBase):
    """Request body for creating a department staff member.

    Carries the plaintext password, hashed in the crud layer. The response
    model has no password field, so it is never echoed back.
    """

    password: str = Field(min_length=8, max_length=128)


class DepartmentStaffUpdate(SQLModel):
    """Request body for a partial update; unset fields are left untouched."""

    department_id: Optional[str] = Field(default=None)
    first_name: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=100)
    email: Optional[str] = Field(default=None, max_length=255)
    phone: Optional[str] = Field(default=None, max_length=10)
    is_active: Optional[bool] = Field(default=None)
