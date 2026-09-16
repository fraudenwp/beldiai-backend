"""Data access layer: async database operations for the slapolicy table."""

from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func, insert, select, update

from src.models.categories.basemodels.for_sqlmodels.sla_policy import (
    SlaPolicyResponse,
)
from src.models.categories.basemodels.response.sla import SlaPoliciesResponse
from src.models.categories.sqlmodels.sla_policy import (
    SlaPolicy,
    SlaPolicyCreate,
    SlaPolicyUpdate,
)
from src.utils.identifier import uuid7_str


class SlaPolicyCRUD:
    """Async database operations for SLA policies.

    Every read filters out soft-deleted rows; deletes stamp deleted_at.
    """

    @staticmethod
    async def create_policy(
        data: SlaPolicyCreate, db: AsyncSession
    ) -> SlaPolicyResponse:
        """Create a new SLA policy."""
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        row_id = uuid7_str()
        stmt = (
            insert(SlaPolicy)
            .values(
                id=row_id,
                name=data.name,
                description=data.description,
                department_id=data.department_id,
                request_category_id=data.request_category_id,
                target_hours=data.target_hours,
                warning_threshold_percentage=data.warning_threshold_percentage,
                is_active=data.is_active,
                created_at=now,
                updated_at=now,
            )
            .returning(SlaPolicy)
        )
        result = await db.execute(stmt)
        await db.commit()
        row = result.scalars().first()
        return SlaPolicyResponse.model_validate(row)

    @staticmethod
    async def read_policy(
        policy_id: str, db: AsyncSession
    ) -> Optional[SlaPolicyResponse]:
        """Fetch an active SLA policy by ID."""
        result = await db.execute(
            select(SlaPolicy).where(
                SlaPolicy.id == policy_id, SlaPolicy.deleted_at.is_(None)
            )
        )
        row = result.scalars().first()
        return SlaPolicyResponse.model_validate(row) if row else None

    @staticmethod
    async def read_policies(
        skip: int,
        limit: int,
        db: AsyncSession,
        department_id: Optional[str] = None,
        request_category_id: Optional[str] = None,
        is_active: Optional[bool] = None,
    ) -> SlaPoliciesResponse:
        """Page through SLA policies with optional department/category filters."""
        conditions = [SlaPolicy.deleted_at.is_(None)]
        if department_id is not None:
            conditions.append(SlaPolicy.department_id == department_id)
        if request_category_id is not None:
            conditions.append(SlaPolicy.request_category_id == request_category_id)
        if is_active is not None:
            conditions.append(SlaPolicy.is_active == is_active)

        total = (
            await db.execute(
                select(func.count()).select_from(SlaPolicy).where(*conditions)
            )
        ).scalar() or 0

        result = await db.execute(
            select(SlaPolicy)
            .where(*conditions)
            .order_by(SlaPolicy.id)
            .offset(skip)
            .limit(limit)
        )
        policies = [
            SlaPolicyResponse.model_validate(row) for row in result.scalars().all()
        ]
        return SlaPoliciesResponse(total=total, policies=policies)

    @staticmethod
    async def update_policy(
        policy_id: str, data: SlaPolicyUpdate, db: AsyncSession
    ) -> Optional[SlaPolicyResponse]:
        """Partially update an SLA policy; unset fields remain untouched."""
        values = data.model_dump(exclude_unset=True)
        if not values:
            return await SlaPolicyCRUD.read_policy(policy_id, db)

        values["updated_at"] = datetime.now(timezone.utc).replace(tzinfo=None)
        stmt = (
            update(SlaPolicy)
            .where(SlaPolicy.id == policy_id, SlaPolicy.deleted_at.is_(None))
            .values(**values)
            .returning(SlaPolicy)
        )
        result = await db.execute(stmt)
        await db.commit()
        row = result.scalars().first()
        return SlaPolicyResponse.model_validate(row) if row else None

    @staticmethod
    async def delete_policy(policy_id: str, db: AsyncSession) -> bool:
        """Soft-delete an SLA policy by stamping deleted_at."""
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        stmt = (
            update(SlaPolicy)
            .where(SlaPolicy.id == policy_id, SlaPolicy.deleted_at.is_(None))
            .values(deleted_at=now)
            .returning(SlaPolicy.id)
        )
        result = await db.execute(stmt)
        await db.commit()
        return result.scalars().first() is not None

    @staticmethod
    async def resolve_policy_for_request(
        department_id: Optional[str],
        request_category_id: Optional[str],
        db: AsyncSession,
    ) -> Optional[SlaPolicyResponse]:
        """Find the best-matching active SLA policy for a request.

        Resolution hierarchy (most specific to least specific):
        1. Both department_id AND request_category_id match.
        2. request_category_id matches (department-independent category rule).
        3. department_id matches (category-independent department rule).
        4. Global fallback policy (both department_id and category_id are NULL).
        """
        # Fetch all active policies that could match this request
        conditions = [
            SlaPolicy.deleted_at.is_(None),
            SlaPolicy.is_active.is_(True),
        ]
        result = await db.execute(select(SlaPolicy).where(*conditions))
        policies: List[SlaPolicy] = list(result.scalars().all())

        # 1. Exact match on both department and category
        if department_id and request_category_id:
            for p in policies:
                if (
                    p.department_id == department_id
                    and p.request_category_id == request_category_id
                ):
                    return SlaPolicyResponse.model_validate(p)

        # 2. Match on category only
        if request_category_id:
            for p in policies:
                if (
                    p.request_category_id == request_category_id
                    and p.department_id is None
                ):
                    return SlaPolicyResponse.model_validate(p)

        # 3. Match on department only
        if department_id:
            for p in policies:
                if p.department_id == department_id and p.request_category_id is None:
                    return SlaPolicyResponse.model_validate(p)

        # 4. Global fallback (both are None)
        for p in policies:
            if p.department_id is None and p.request_category_id is None:
                return SlaPolicyResponse.model_validate(p)

        return None
