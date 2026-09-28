"""Service layer: SLA calculation engine and resolution rules."""

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Union

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import select

from src.constants.resolution_status import ResolutionStatus
from src.constants.role import Role
from src.constants.sla_status import SlaStatus
from src.crud.sla_policy import SlaPolicyCRUD
from src.models.categories.basemodels.for_sqlmodels.sla_policy import (
    SlaPolicyResponse,
)
from src.models.categories.basemodels.response.sla import (
    DepartmentSlaBreakdown,
    SlaReportSummaryResponse,
    SlaStatusResponse,
    SlaViolationItemResponse,
    SlaViolationsResponse,
)
from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.department_staff import DepartmentStaff
from src.models.categories.sqlmodels.request import Request
from src.models.categories.sqlmodels.request_category import RequestCategory
from src.models.categories.sqlmodels.request_resolution_status_history import (
    RequestResolutionStatusHistory,
)
from src.models.categories.sqlmodels.sla_policy import SlaPolicy
from src.services.sla_policy_matching import match_policy
from src.utils.current_user import CurrentUser
from src.utils.timestamps import as_utc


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

        now_utc = as_utc(as_of if as_of is not None else datetime.now(timezone.utc))
        started_at_utc = as_utc(request.created_at)

        # Check if the request has reached a terminal resolution status
        is_closed = request.resolution_status in (
            ResolutionStatus.RESOLVED,
            ResolutionStatus.UNRESOLVED,
        )

        stopped_at_utc: Optional[datetime] = None
        if is_closed:
            if stopped_at is not None:
                stopped_at_utc = as_utc(stopped_at)
            elif request.updated_at is not None:
                stopped_at_utc = as_utc(request.updated_at)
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
                # Earliest transition into the current status, not the latest:
                # a request that was resolved, reopened and resolved again was
                # answered the first time, and ReportCRUD's own average
                # resolution time measures it the same way (MIN of the RESOLVED
                # transitions). Two figures for "how long did this take" that
                # disagree would be worse than either.
                .order_by(RequestResolutionStatusHistory.id.asc())
            )
            hist_result = await db.execute(history_stmt)
            first_transition = hist_result.scalars().first()
            if first_transition:
                stopped_at = first_transition.created_at
            else:
                stopped_at = request.updated_at

        return SlaService.calculate_sla(
            request=request,
            policy=policy,
            as_of=as_of,
            stopped_at=stopped_at,
        )

    @staticmethod
    async def get_sla_violations(
        current_user: CurrentUser,
        db: AsyncSession,
        *,
        skip: int = 0,
        limit: int = 100,
        status_filter: Optional[SlaStatus] = None,
        department_id: Optional[str] = None,
        request_category_id: Optional[str] = None,
        as_of: Optional[datetime] = None,
    ) -> SlaViolationsResponse:
        """Fetch ongoing requests violating or approaching their SLA target.

        Enforces department visibility scoping:
        - Staff only see requests belonging to their assigned department.
        - Administrators can see across all departments or filter as desired.
        """
        # 1. Enforce visibility scoping
        effective_department_id = department_id
        if current_user.role == Role.STAFF:
            staff = await db.get(DepartmentStaff, current_user.id)
            if staff is None or staff.department_id is None:
                return SlaViolationsResponse(total=0, items=[])
            if department_id is not None and department_id != staff.department_id:
                return SlaViolationsResponse(total=0, items=[])
            effective_department_id = staff.department_id

        # 2. Query ongoing requests
        conditions = [
            Request.deleted_at.is_(None),
            Request.resolution_status == ResolutionStatus.ONGOING,
        ]
        if effective_department_id is not None:
            conditions.append(Request.department_id == effective_department_id)
        if request_category_id is not None:
            conditions.append(Request.request_category_id == request_category_id)

        req_stmt = select(Request).where(*conditions).order_by(Request.created_at.asc())
        requests: List[Request] = list((await db.execute(req_stmt)).scalars().all())
        if not requests:
            return SlaViolationsResponse(total=0, items=[])

        # 3. Preload active policies
        pol_stmt = select(SlaPolicy).where(
            SlaPolicy.deleted_at.is_(None),
            SlaPolicy.is_active.is_(True),
        )
        policies: List[SlaPolicy] = list((await db.execute(pol_stmt)).scalars().all())

        # 4. Preload department and category names for rich presentation
        dept_stmt = select(Department).where(Department.deleted_at.is_(None))
        dept_map: Dict[str, str] = {
            d.id: d.name for d in (await db.execute(dept_stmt)).scalars().all()
        }

        cat_stmt = select(RequestCategory).where(RequestCategory.deleted_at.is_(None))
        cat_map: Dict[str, str] = {
            c.id: c.name for c in (await db.execute(cat_stmt)).scalars().all()
        }

        # 5. Evaluate SLA status for each request
        matching_items: List[SlaViolationItemResponse] = []
        for req in requests:
            matched_policy = match_policy(
                req.department_id, req.request_category_id, policies
            )
            sla = SlaService.calculate_sla(req, matched_policy, as_of=as_of)
            if sla is None:
                continue

            # Filtering by status
            if status_filter is not None:
                if sla.status != status_filter:
                    continue
            else:
                # Default for violations endpoint: approaching or breached
                if sla.status not in (SlaStatus.APPROACHING, SlaStatus.BREACHED):
                    continue

            item = SlaViolationItemResponse(
                request_id=req.id,
                tracking_code=req.tracking_code,
                description=req.description,
                department_id=req.department_id,
                department_name=dept_map.get(req.department_id or ""),
                request_category_id=req.request_category_id,
                category_name=cat_map.get(req.request_category_id or ""),
                status=sla.status,
                policy_id=sla.policy_id,
                policy_name=sla.policy_name,
                target_hours=sla.target_hours,
                started_at=sla.started_at,
                deadline=sla.deadline,
                elapsed_seconds=sla.elapsed_seconds,
                remaining_seconds=sla.remaining_seconds,
                breached_by_seconds=sla.breached_by_seconds,
                percentage_elapsed=sla.percentage_elapsed,
            )
            matching_items.append(item)

        # Sort: BREACHED first (most overdue first), then APPROACHING (closest to deadline first)
        matching_items.sort(
            key=lambda x: (
                0 if x.status == SlaStatus.BREACHED else 1,
                -(x.breached_by_seconds or 0)
                if x.status == SlaStatus.BREACHED
                else (x.remaining_seconds or 0),
            )
        )

        total = len(matching_items)
        paged_items = matching_items[skip : skip + limit]
        return SlaViolationsResponse(total=total, items=paged_items)

    @staticmethod
    async def get_sla_summary_report(
        current_user: CurrentUser,
        db: AsyncSession,
        *,
        as_of: Optional[datetime] = None,
    ) -> SlaReportSummaryResponse:
        """Executive summary of SLA compliance across ongoing requests.

        Scoped the same way every request read is (see
        RequestCRUD._visibility_conditions): a staff member gets their own
        department's figures, an administrator the whole municipality.
        Without that scope this handed a staff member every other
        department's compliance rate.
        """
        department_filter: Optional[str] = None
        if current_user.role == Role.STAFF:
            staff = await db.get(DepartmentStaff, current_user.id)
            if staff is None or staff.department_id is None:
                return SlaReportSummaryResponse(
                    total_evaluated=0,
                    compliant_count=0,
                    approaching_count=0,
                    breached_count=0,
                    compliance_rate=100.0,
                    departments=[],
                )
            department_filter = staff.department_id

        # 1. Preload active policies
        pol_stmt = select(SlaPolicy).where(
            SlaPolicy.deleted_at.is_(None),
            SlaPolicy.is_active.is_(True),
        )
        policies: List[SlaPolicy] = list((await db.execute(pol_stmt)).scalars().all())

        # 2. Preload ongoing requests
        req_conditions = [
            Request.deleted_at.is_(None),
            Request.resolution_status == ResolutionStatus.ONGOING,
        ]
        if department_filter is not None:
            req_conditions.append(Request.department_id == department_filter)
        req_stmt = select(Request).where(*req_conditions)
        requests: List[Request] = list((await db.execute(req_stmt)).scalars().all())

        # 3. Preload departments
        dept_stmt = select(Department).where(Department.deleted_at.is_(None))
        dept_map: Dict[str, str] = {
            d.id: d.name for d in (await db.execute(dept_stmt)).scalars().all()
        }

        # Track department stats: {dept_id: {"total": 0, "compliant": 0, "approaching": 0, "breached": 0}}
        dept_stats: Dict[Optional[str], Dict[str, int]] = {}
        total_eval = 0
        compliant_total = 0
        approaching_total = 0
        breached_total = 0

        for req in requests:
            matched_policy = match_policy(
                req.department_id, req.request_category_id, policies
            )
            sla = SlaService.calculate_sla(req, matched_policy, as_of=as_of)
            if sla is None or sla.status == SlaStatus.NO_POLICY:
                continue

            total_eval += 1
            d_id = req.department_id
            if d_id not in dept_stats:
                dept_stats[d_id] = {
                    "total": 0,
                    "compliant": 0,
                    "approaching": 0,
                    "breached": 0,
                }
            dept_stats[d_id]["total"] += 1

            if sla.status == SlaStatus.COMPLIANT:
                compliant_total += 1
                dept_stats[d_id]["compliant"] += 1
            elif sla.status == SlaStatus.APPROACHING:
                approaching_total += 1
                dept_stats[d_id]["approaching"] += 1
            elif sla.status == SlaStatus.BREACHED:
                breached_total += 1
                dept_stats[d_id]["breached"] += 1

        overall_compliance_rate = (
            round((compliant_total / total_eval) * 100.0, 1)
            if total_eval > 0
            else 100.0
        )

        dept_breakdowns: List[DepartmentSlaBreakdown] = []
        for d_id, stats in dept_stats.items():
            tot = stats["total"]
            comp = stats["compliant"]
            rate = round((comp / tot) * 100.0, 1) if tot > 0 else 100.0
            dept_breakdowns.append(
                DepartmentSlaBreakdown(
                    department_id=d_id,
                    department_name=dept_map.get(d_id or "", "Atanmamış"),
                    total_requests=tot,
                    compliant_count=comp,
                    approaching_count=stats["approaching"],
                    breached_count=stats["breached"],
                    compliance_rate=rate,
                )
            )

        dept_breakdowns.sort(key=lambda x: x.compliance_rate)

        return SlaReportSummaryResponse(
            total_evaluated=total_eval,
            compliant_count=compliant_total,
            approaching_count=approaching_total,
            breached_count=breached_total,
            compliance_rate=overall_compliance_rate,
            departments=dept_breakdowns,
        )
