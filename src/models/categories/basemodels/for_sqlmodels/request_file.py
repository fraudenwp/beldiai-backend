from src.models.categories.basemodels.for_sqlmodels.base import ResponseBase


class RequestFileResponse(ResponseBase):
    """Response body for a single file attached to a request."""

    request_id: str
    file_type: str
    file_path: str
    original_filename: str
