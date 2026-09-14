from typing import Optional

from src.constants.notification_channel import NotificationChannel
from src.constants.notification_event_type import NotificationEventType
from src.constants.notification_status import NotificationStatus
from src.models.categories.basemodels.for_sqlmodels.base import ResponseBase
from src.utils.timestamps import UtcDatetime


class RequestNotificationResponse(ResponseBase):
    """Response body for a single request notification attempt."""

    request_id: str
    event_type: NotificationEventType
    channel: NotificationChannel
    status: NotificationStatus
    recipient: Optional[str] = None
    subject: Optional[str] = None
    body_snippet: Optional[str] = None
    error_message: Optional[str] = None
    idempotency_key: str
    sent_at: Optional[UtcDatetime] = None
