"""Data access layer: async database operations for the incident table."""

from typing import Optional

from sqlalchemy import and_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func, insert, select, update

from src.constants.resolution_status import ResolutionStatus
from src.constants.role import Role
from src.models.categories.basemodels.for_sqlmodels.incident import IncidentResponse
from src.models.categories.basemodels.response.incident import IncidentsResponse
from src.models.categories.sqlmodels.department_staff import DepartmentStaff
from src.models.categories.sqlmodels.incident import Incident, IncidentUpdate
from src.utils.current_user import CurrentUser


class IncidentCRUD:
    """Every read filters out soft-deleted rows. Incidents are an operator
    concept -- citizens never see one, so every method here is reached
    through a staff/administrator-only endpoint (see
    src/controllers/incident.py).
    """

    @staticmethod
    async def _read_one(condition, db: AsyncSession) -> Optional[IncidentResponse]:
        result = await db.execute(
            select(Incident).where(condition, Incident.deleted_at.is_(None))
        )
        incident = result.scalars().one_or_none()
        return IncidentResponse.model_validate(incident) if incident else None

    @staticmethod
    async def _visibility_conditions(
        current_user: CurrentUser, db: AsyncSession
    ) -> list:
        """Extra WHERE conditions enforcing what this caller may see or touch.

        Mirrors RequestCRUD._visibility_conditions, scoped through
        Incident.department_id instead of Request.department_id. A citizen
        is never routed to these endpoints at all (staff/administrator-only,
        see the controller), but a condition that can never match is kept
        here anyway rather than assuming the caller is always one of the
        two allowed roles -- same defensive posture as the request-side
        version for a stale staff account.
        """
        if current_user.role == Role.CITIZEN:
            return [Incident.id.is_(None)]
        if current_user.role == Role.STAFF:
            staff = await db.get(DepartmentStaff, current_user.id)
            if staff is None:
                return [Incident.id.is_(None)]
            return [Incident.department_id == staff.department_id]
        return []

    @staticmethod
    async def read_incident(
        incident_id: str, db: AsyncSession, current_user: CurrentUser
    ) -> Optional[IncidentResponse]:
        conditions = [Incident.id == incident_id]
        conditions += await IncidentCRUD._visibility_conditions(current_user, db)
        return await IncidentCRUD._read_one(and_(*conditions), db)

    @staticmethod
    async def read_incident_unscoped(
        incident_id: str, db: AsyncSession
    ) -> Optional[IncidentResponse]:
        """Read with no visibility scoping -- for internal callers
        (src/services/incident_linking.py) that already verified the
        caller's access through the Request rows it read via RequestCRUD
        (which applies its own scoping), the same "already checked
        upstream" reasoning RequestCRUD.request_exists follows for the
        notification task.
        """
        return await IncidentCRUD._read_one(Incident.id == incident_id, db)

    @staticmethod
    async def create_from_request(
        request_category_id: str,
        department_id: str,
        db: AsyncSession,
        *,
        commit: bool = True,
    ) -> IncidentResponse:
        """Insert a new Incident, category/department copied from the
        request that first anchors it -- see the model's own docstring for
        why these two columns are frozen at creation rather than editable
        afterwards.

        `commit=False` lets src/services/incident_linking.py fold this into
        the same transaction as the Request.incident_id update and the
        IncidentLinkHistory rows it writes right after, so a failure
        anywhere rolls all of it back together.
        """
        result = await db.execute(
            insert(Incident)
            .values(
                request_category_id=request_category_id,
                department_id=department_id,
            )
            .returning(Incident)
        )
        row = result.scalars().one()
        if commit:
            await db.commit()
        return IncidentResponse.model_validate(row)

    @staticmethod
    async def read_incidents(
        skip: int,
        limit: int,
        db: AsyncSession,
        current_user: CurrentUser,
        resolution_status: Optional[ResolutionStatus] = None,
    ) -> IncidentsResponse:
        """Page through incidents, optionally narrowed by resolution_status."""
        conditions = [Incident.deleted_at.is_(None)]
        conditions += await IncidentCRUD._visibility_conditions(current_user, db)
        if resolution_status is not None:
            conditions.append(Incident.resolution_status == resolution_status)

        total = (
            await db.execute(
                select(func.count()).select_from(Incident).where(*conditions)
            )
        ).scalar()

        # UUIDv7 keys sort by creation time, so the primary key index alone
        # gives a stable, chronological page without touching created_at.
        result = await db.execute(
            select(Incident)
            .where(*conditions)
            .order_by(Incident.id)
            .offset(skip)
            .limit(limit)
        )
        incidents = [IncidentResponse.model_validate(row) for row in result.scalars()]
        return IncidentsResponse(total=total, incidents=incidents)

    @staticmethod
    async def update_incident(
        incident_id: str,
        data: IncidentUpdate,
        db: AsyncSession,
        current_user: CurrentUser,
        changed_by_staff_id: Optional[str] = None,
        changed_by_administrator_id: Optional[str] = None,
    ) -> Optional[IncidentResponse]:
        """Partial update, restricted to staff/administrator (controller's
        Depends). Staff may only touch their own department's incidents --
        folded into the WHERE clause so an out-of-scope id behaves exactly
        like a missing one, same as RequestCRUD.update_request.

        `changed_by_staff_id`/`changed_by_administrator_id` are accepted
        now but unused: propagating a resolution_status change onto every
        linked Request (writing each one's own
        RequestResolutionStatusHistory row and notifying the citizen) is
        PR 3's concern, not this PR's -- issue #35 PR 1 only ever updates
        the Incident row itself. Taking the actor ids in the signature now
        means PR 3 does not have to touch every call site again to add
        them later.
        """
        payload = data.model_dump(exclude_unset=True)
        if not payload:
            return await IncidentCRUD.read_incident(incident_id, db, current_user)

        conditions = [Incident.id == incident_id, Incident.deleted_at.is_(None)]
        conditions += await IncidentCRUD._visibility_conditions(current_user, db)

        result = await db.execute(
            update(Incident).where(*conditions).values(**payload).returning(Incident)
        )
        incident = result.scalars().one_or_none()
        await db.commit()
        return IncidentResponse.model_validate(incident) if incident else None
