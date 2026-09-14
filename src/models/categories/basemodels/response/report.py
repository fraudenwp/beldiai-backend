"""Response shapes for the administrator's report/stats screen.

Everything the dashboard needs comes back in one call (like the combined
history endpoint) rather than five round trips -- the admin screen renders
all of these at once, so there's no case where the client wants only one
slice without the rest.
"""

from datetime import date
from typing import List, Optional

from pydantic import BaseModel

from src.constants.resolution_status import ResolutionStatus
from src.constants.review_status import ReviewStatus


class DepartmentCount(BaseModel):
    department_id: Optional[str]
    department_name: Optional[str]
    count: int


class CategoryCount(BaseModel):
    request_category_id: Optional[str]
    request_category_name: Optional[str]
    count: int


class ReviewStatusCount(BaseModel):
    status: ReviewStatus
    count: int


class ResolutionStatusCount(BaseModel):
    status: ResolutionStatus
    count: int


class DailyCount(BaseModel):
    """One bucket in the requests-over-time series.

    `day` is a calendar day in Turkish time. The series lists every day of
    the requested window, oldest first, with zero for days without requests.
    """

    day: date
    count: int


class ReportSummaryResponse(BaseModel):
    total_requests: int
    by_department: List[DepartmentCount]
    by_category: List[CategoryCount]
    by_review_status: List[ReviewStatusCount]
    by_resolution_status: List[ResolutionStatusCount]
    requests_over_time: List[DailyCount]
    # None when no request has ever reached "çözüldü" -- there's nothing
    # to average yet, and 0 would misleadingly read as "instant resolution".
    average_resolution_hours: Optional[float]
