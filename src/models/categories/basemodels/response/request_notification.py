from typing import List

from pydantic import BaseModel

from src.models.categories.basemodels.for_sqlmodels.request_notification import (
    RequestNotificationResponse,
)


class RequestNotificationsResponse(BaseModel):
    """Paginated list of notification attempts for a request."""

    total: int
    notifications: List[RequestNotificationResponse]
