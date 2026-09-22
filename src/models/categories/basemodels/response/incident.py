from typing import List

from pydantic import BaseModel

from src.models.categories.basemodels.for_sqlmodels.incident import IncidentResponse


class IncidentsResponse(BaseModel):
    """Paginated list of incidents.

    `total` counts every matching row, not just the page, so the client can
    size its pager without a second request.
    """

    total: int
    incidents: List[IncidentResponse]
