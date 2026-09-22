"""Incident endpoints. Kept thin: each route delegates straight to the crud
layer. Incidents are an operator concept (issue #35 PR 1) -- every route
here is staff/administrator-only, citizens never see one.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from src.constants.resolution_status import ResolutionStatus
from src.constants.role import Role
from src.crud.incident import IncidentCRUD
from src.database import get_session
from src.models.categories.basemodels.for_sqlmodels.incident import IncidentResponse
from src.models.categories.basemodels.response.incident import IncidentsResponse
from src.utils.current_user import CurrentUser, require_role

router = APIRouter(prefix="/incident", tags=["incident"])


class IncidentController:
    """HTTP concerns only: status codes, 404s, query-parameter validation."""

    @staticmethod
    @router.get(
        "/",
        response_model=IncidentsResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_incidents(
        skip: int = Query(0, ge=0),
        limit: int = Query(100, ge=1, le=1000),
        resolution_status: Optional[ResolutionStatus] = Query(default=None),
        current_user: CurrentUser = Depends(
            require_role(Role.STAFF, Role.ADMINISTRATOR)
        ),
        db: AsyncSession = Depends(get_session),
    ):
        return await IncidentCRUD.read_incidents(
            skip, limit, db, current_user, resolution_status=resolution_status
        )

    @staticmethod
    @router.get(
        "/{incident_id}",
        response_model=IncidentResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_incident(
        incident_id: str,
        current_user: CurrentUser = Depends(
            require_role(Role.STAFF, Role.ADMINISTRATOR)
        ),
        db: AsyncSession = Depends(get_session),
    ):
        incident = await IncidentCRUD.read_incident(incident_id, db, current_user)
        if incident is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "incident-not-found")
        return incident
