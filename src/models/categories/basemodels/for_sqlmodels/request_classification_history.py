from typing import Optional

from src.constants.classifier_name import ClassifierName
from src.models.categories.basemodels.for_sqlmodels.base import ResponseBase


class RequestClassificationHistoryResponse(ResponseBase):
    """Response body for a single classification attempt."""

    request_id: str
    classifier_name: ClassifierName
    predicted_category_id: Optional[str] = None
    confidence: Optional[float] = None
    second_predicted_category_id: Optional[str] = None
    second_confidence: Optional[float] = None
    overridden_by_staff_id: Optional[str] = None
    overridden_by_administrator_id: Optional[str] = None
    overridden_is_spam: Optional[bool] = None
    overridden_is_suspicious: Optional[bool] = None
    error_message: Optional[str] = None
