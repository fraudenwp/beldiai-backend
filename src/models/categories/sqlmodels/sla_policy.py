from typing import TYPE_CHECKING, Optional

from sqlalchemy import Column, ForeignKey
from sqlmodel import Field, Relationship, SQLModel

from src.models.categories.sqlmodels.base import TableBase

if TYPE_CHECKING:
    from src.models.categories.sqlmodels.department import Department
    from src.models.categories.sqlmodels.request_category import RequestCategory


class SlaPolicyBase(SQLModel):
    """Fields shared by the table model and the create/update schemas."""

    name: str = Field(max_length=100)
    description: Optional[str] = Field(default=None, max_length=500)
    department_id: Optional[str] = None
    request_category_id: Optional[str] = None
    target_hours: int = Field(gt=0)
    warning_threshold_percentage: int = Field(default=80, ge=1, le=99)
    is_active: bool = Field(default=True)


class SlaPolicy(SlaPolicyBase, TableBase, table=True):
    """SLA policy defining response time targets for a department and/or category."""

    name: str = Field(max_length=100, index=True, nullable=False)
    description: Optional[str] = Field(default=None, max_length=500, nullable=True)

    department_id: Optional[str] = Field(
        default=None,
        sa_column=Column(
            ForeignKey("department.id", ondelete="CASCADE"),
            nullable=True,
            index=True,
        ),
    )
    request_category_id: Optional[str] = Field(
        default=None,
        sa_column=Column(
            ForeignKey("requestcategory.id", ondelete="CASCADE"),
            nullable=True,
            index=True,
        ),
    )
    target_hours: int = Field(nullable=False)
    warning_threshold_percentage: int = Field(default=80, nullable=False)
    # Indexed: the migration creates ix_slapolicy_is_active, and every policy
    # read filters on it (only active policies ever match a request).
    is_active: bool = Field(default=True, nullable=False, index=True)

    department: Optional["Department"] = Relationship(
        sa_relationship_kwargs=dict(lazy="noload"),
    )
    request_category: Optional["RequestCategory"] = Relationship(
        sa_relationship_kwargs=dict(lazy="noload"),
    )


class SlaPolicyCreate(SlaPolicyBase):
    """Request body for creating an SLA policy."""


class SlaPolicyUpdate(SQLModel):
    """Request body for updating an SLA policy; unset fields are untouched."""

    name: Optional[str] = Field(default=None, max_length=100)
    description: Optional[str] = Field(default=None, max_length=500)
    department_id: Optional[str] = None
    request_category_id: Optional[str] = None
    target_hours: Optional[int] = Field(default=None, gt=0)
    warning_threshold_percentage: Optional[int] = Field(default=None, ge=1, le=99)
    is_active: Optional[bool] = None
