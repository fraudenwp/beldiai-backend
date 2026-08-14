from datetime import datetime

from sqlalchemy import DateTime, func
from sqlmodel import Field, SQLModel

from src.enums.review_status import ReviewStatus
from src.enums.resolution_status import ResolutionStatus

class Request(SQLModel, table=True):
    __tablename__ = "requests"

    id: int | None = Field(default=None, primary_key=True)

    user_id: int | None = Field(
        default=None,
        foreign_key="users.id",
        ondelete="RESTRICT",
        nullable=True,
    )

    guest_name: str | None = Field(
        default=None,
        max_length=200,
        nullable=True,
    )

    guest_email: str | None = Field(
        default=None,
        max_length=255,
        nullable=True,
    )

    request_type_id: int | None = Field(
        default=None,
        foreign_key="request_types.id",
        ondelete="SET NULL",
        nullable=True,
    )

    request_category_id: int | None = Field(
            default=None,
            foreign_key="request_categories.id",
            ondelete="SET NULL",
            nullable=True,
        )

    department_id: int | None = Field(
        default=None,
        foreign_key="departments.id",
        ondelete="SET NULL",
        nullable=True,
    )

    description: str = Field(
        max_length=5000,
        nullable=False,
    )

    priority_score: float = Field(
        default=50.0,
        ge=0.0,
        le=100.0,
        nullable=False,
    )

    is_spam: bool = Field(
        default=False,
        nullable=False,
    )

    is_suspicious: bool = Field(
        default=False,
        nullable=False,
    )

    review_status: ReviewStatus = Field(
        default=ReviewStatus.PENDING,
        nullable=False,
    )

    resolution_status: ResolutionStatus = Field(
        default=ResolutionStatus.ONGOING,
        nullable=False,
    )

    created_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now()},
        nullable=False
    )

    updated_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={
            "server_default": func.now(),
            "onupdate": func.now(),
        },
        nullable=False
    )

    resolution_description: str | None = Field(
        max_length=5000,
        default=None,
        nullable=True
    )

    is_anonymous: bool = Field(
        default=False,
        nullable=False
    )

    neighbourhood: str | None = Field(
        default=None,
        max_length=150,
        nullable=True,
    )

    street: str | None = Field(
        default=None,
        max_length=150,
        nullable=True,
    )

    tracking_code: str = Field(
        max_length=20,
        unique=True,
        index=True,
        nullable=False
    )

   

