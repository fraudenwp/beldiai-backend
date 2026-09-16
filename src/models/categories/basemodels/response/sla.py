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
