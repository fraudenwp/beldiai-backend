from typing import Optional

from src.models.categories.basemodels.for_sqlmodels.base import ResponseBase


class RequestPriorityHistoryResponse(ResponseBase):
    """Response body for a single priority-scoring attempt."""

    request_id: str
    base_priority: Optional[int] = None
    predicted_urgency: Optional[int] = None
    confidence: Optional[float] = None
    final_priority: int
    overridden_final_priority: Optional[int] = None
    overridden_by_staff_id: Optional[str] = None
    overridden_by_administrator_id: Optional[str] = None
