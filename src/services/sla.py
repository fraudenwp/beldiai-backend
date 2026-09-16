"""Service layer: SLA calculation engine and resolution rules."""

from datetime import datetime, timedelta, timezone
from typing import Optional, Union

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import select

from src.constants.resolution_status import ResolutionStatus
from src.constants.sla_status import SlaStatus
from src.crud.sla_policy import SlaPolicyCRUD
from src.models.categories.basemodels.for_sqlmodels.sla_policy import (
    SlaPolicyResponse,
)
from src.models.categories.basemodels.response.sla import SlaStatusResponse
from src.models.categories.sqlmodels.request import Request
from src.models.categories.sqlmodels.request_resolution_status_history import (
    RequestResolutionStatusHistory,
)
from src.models.categories.sqlmodels.sla_policy import SlaPolicy
from src.utils.timestamps import _as_utc


class SlaService:
    """Calculates SLA lifecycle, elapsed duration, and breach state for requests."""

    @staticmethod
    def calculate_sla(
        request: Request,
        policy: Optional[Union[SlaPolicy, SlaPolicyResponse]],
        *,
        as_of: Optional[datetime] = None,
        stopped_at: Optional[datetime] = None,
    ) -> Optional[SlaStatusResponse]:
        """Pure calculation of SLA status for a given request and policy.

        Rules applied:
        1. Soft-deleted requests are ignored (returns None).
        2. Timer starts at request.created_at (citizen-centric start time).
        3. Transferring between departments does NOT reset started_at.
        4. When policy is None, explicitly returns NO_POLICY status.
        5. Resolved or unresolved requests stop the clock at resolution time;
           they never produce new breaches after being closed.
        6. All timestamp arithmetic is evaluated in UTC.
        """
        if request.deleted_at is not None:
            return None

        now_utc = _as_utc(as_of if as_of is not None else datetime.now(timezone.utc))
        started_at_utc = _as_utc(request.created_at)

        # Check if the request has reached a terminal resolution status
        is_closed = request.resolution_status in (
            ResolutionStatus.RESOLVED,
            ResolutionStatus.UNRESOLVED,
        )

        stopped_at_utc: Optional[datetime] = None
        if is_closed:
            if stopped_at is not None:
                stopped_at_utc = _as_utc(stopped_at)
            elif request.updated_at is not None:
                stopped_at_utc = _as_utc(request.updated_at)
            else:
                stopped_at_utc = now_utc

        # The effective point in time to evaluate duration against
        eval_time = stopped_at_utc if is_closed and stopped_at_utc else now_utc

        # Total elapsed duration in seconds
        elapsed_seconds = max(0, int((eval_time - started_at_utc).total_seconds()))

        # 4. If no SLA policy is configured for this category/department
        if policy is None or not policy.is_active:
            return SlaStatusResponse(
                request_id=request.id,
                status=SlaStatus.NO_POLICY,
                policy_id=None,
                policy_name=None,
                target_hours=None,
                warning_threshold_percentage=None,
                started_at=started_at_utc,
                deadline=None,
                stopped_at=stopped_at_utc,
                elapsed_seconds=elapsed_seconds,
                remaining_seconds=None,
                breached_by_seconds=None,
                percentage_elapsed=None,
            )

        # Policy exists: evaluate target and warning thresholds
        target_seconds = policy.target_hours * 3600
        warning_percentage = policy.warning_threshold_percentage
        warning_seconds = target_seconds * (warning_percentage / 100.0)
        deadline_utc = started_at_utc + timedelta(hours=policy.target_hours)

        percentage_elapsed = (
            round((elapsed_seconds / target_seconds) * 100.0, 2)
            if target_seconds > 0
            else 0.0
        )

        if is_closed:
            # Closed request: frozen state
            if elapsed_seconds <= target_seconds:
                status = SlaStatus.RESOLVED_WITHIN_TARGET
                remaining_seconds = target_seconds - elapsed_seconds
                breached_by_seconds = 0
            else:
                status = SlaStatus.RESOLVED_AFTER_BREACH
                remaining_seconds = 0
                breached_by_seconds = elapsed_seconds - target_seconds
        else:
            # Open request: live state
            if elapsed_seconds < warning_seconds:
                status = SlaStatus.COMPLIANT
                remaining_seconds = target_seconds - elapsed_seconds
                breached_by_seconds = 0
            elif warning_seconds <= elapsed_seconds < target_seconds:
                status = SlaStatus.APPROACHING
                remaining_seconds = target_seconds - elapsed_seconds
                breached_by_seconds = 0
            else:
                status = SlaStatus.BREACHED
                remaining_seconds = 0
                breached_by_seconds = elapsed_seconds - target_seconds

        return SlaStatusResponse(
            request_id=request.id,
            status=status,
            policy_id=policy.id,
            policy_name=policy.name,
            target_hours=policy.target_hours,
            warning_threshold_percentage=policy.warning_threshold_percentage,
            started_at=started_at_utc,
            deadline=deadline_utc,
            stopped_at=stopped_at_utc,
            elapsed_seconds=elapsed_seconds,
            remaining_seconds=remaining_seconds,
            breached_by_seconds=breached_by_seconds,
            percentage_elapsed=percentage_elapsed,
        )

    @staticmethod
    async def calculate_request_sla(
        request_id: str,
        db: AsyncSession,
        *,
        as_of: Optional[datetime] = None,
    ) -> Optional[SlaStatusResponse]:
        """Fetch request and its resolution history from DB, then compute SLA."""
        result = await db.execute(
            select(Request).where(
                Request.id == request_id, Request.deleted_at.is_(None)
            )
        )
        request = result.scalars().first()
        if not request:
            return None

        # Resolve the applicable policy
        policy = await SlaPolicyCRUD.resolve_policy_for_request(
            department_id=request.department_id,
            request_category_id=request.request_category_id,
            db=db,
        )

        # If closed, find the earliest transition to RESOLVED/UNRESOLVED
        stopped_at: Optional[datetime] = None
        if request.resolution_status in (
            ResolutionStatus.RESOLVED,
            ResolutionStatus.UNRESOLVED,
        ):
            history_stmt = (
                select(RequestResolutionStatusHistory)
                .where(
                    RequestResolutionStatusHistory.request_id == request.id,
                    RequestResolutionStatusHistory.deleted_at.is_(None),
                    RequestResolutionStatusHistory.status == request.resolution_status,
                )
                .order_by(RequestResolutionStatusHistory.id.desc())
            )
            hist_result = await db.execute(history_stmt)
            latest_transition = hist_result.scalars().first()
            if latest_transition:
                stopped_at = latest_transition.created_at
            else:
                stopped_at = request.updated_at

        return SlaService.calculate_sla(
            request=request,
            policy=policy,
            as_of=as_of,
            stopped_at=stopped_at,
        )
