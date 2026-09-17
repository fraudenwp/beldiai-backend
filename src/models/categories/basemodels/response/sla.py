from typing import List, Optional

from pydantic import BaseModel

from src.constants.sla_status import SlaStatus
from src.models.categories.basemodels.for_sqlmodels.sla_policy import (
    SlaPolicyResponse,
)
from src.utils.timestamps import UtcDatetime


class SlaStatusResponse(BaseModel):
    """SLA lifecycle, calculation and breach status of a request."""

    request_id: str
    status: SlaStatus
    policy_id: Optional[str] = None
    policy_name: Optional[str] = None
    target_hours: Optional[int] = None
    warning_threshold_percentage: Optional[int] = None
    started_at: UtcDatetime
    deadline: Optional[UtcDatetime] = None
    stopped_at: Optional[UtcDatetime] = None
    elapsed_seconds: int
    remaining_seconds: Optional[int] = None
    breached_by_seconds: Optional[int] = None
    percentage_elapsed: Optional[float] = None


class SlaPoliciesResponse(BaseModel):
    """Paginated or listed SLA policies."""

    total: int
    policies: List[SlaPolicyResponse]


class SlaViolationItemResponse(BaseModel):
    """A request that is breaching or approaching its SLA deadline, with full context."""

    request_id: str
    tracking_code: str
    description: str
    department_id: Optional[str] = None
    department_name: Optional[str] = None
    request_category_id: Optional[str] = None
    category_name: Optional[str] = None
    status: SlaStatus
    policy_id: Optional[str] = None
    policy_name: Optional[str] = None
    target_hours: Optional[int] = None
    started_at: UtcDatetime
    deadline: Optional[UtcDatetime] = None
    elapsed_seconds: int
    remaining_seconds: Optional[int] = None
    breached_by_seconds: Optional[int] = None
    percentage_elapsed: Optional[float] = None


class SlaViolationsResponse(BaseModel):
    """Paginated list of requests currently violating or approaching their SLA targets."""

    total: int
    items: List[SlaViolationItemResponse]


class DepartmentSlaBreakdown(BaseModel):
    """SLA metrics breakdown for a specific municipal department."""

    department_id: Optional[str] = None
    department_name: Optional[str] = None
    total_requests: int
    compliant_count: int
    approaching_count: int
    breached_count: int
    compliance_rate: float


class SlaReportSummaryResponse(BaseModel):
    """Executive SLA health and compliance summary across active requests."""

    total_evaluated: int
    compliant_count: int
    approaching_count: int
    breached_count: int
    compliance_rate: float
    departments: List[DepartmentSlaBreakdown]
