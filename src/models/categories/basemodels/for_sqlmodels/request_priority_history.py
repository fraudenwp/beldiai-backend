from typing import Optional

from src.models.categories.basemodels.for_sqlmodels.base import ResponseBase


class RequestPriorityHistoryResponse(ResponseBase):
    """Response body for a single priority-scoring attempt."""

    request_id: str
    base_priority: int
    predicted_urgency: Optional[int] = None
    confidence: Optional[float] = None
    final_priority: int
