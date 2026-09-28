"""Report endpoints. Kept thin: the route delegates straight to the crud
layer.
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from src.constants.role import Role
from src.crud.report import ReportCRUD
from src.database import get_session
from src.models.categories.basemodels.response.report import ReportSummaryResponse
from src.models.categories.basemodels.response.sla import SlaReportSummaryResponse
from src.services.sla import SlaService
from src.utils.current_user import CurrentUser, require_role

router = APIRouter(prefix="/report", tags=["report"])


class ReportController:
    """HTTP concerns only: status codes, query-parameter validation."""

    @staticmethod
    @router.get(
        "/summary",
        response_model=ReportSummaryResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_summary(
        days: int = Query(30, ge=1, le=365),
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        return await ReportCRUD.get_summary(db, days=days)

    @staticmethod
    @router.get(
        "/sla",
        response_model=SlaReportSummaryResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_sla_report(
        current_user: CurrentUser = Depends(
            require_role(Role.STAFF, Role.ADMINISTRATOR)
        ),
        db: AsyncSession = Depends(get_session),
    ):
        return await SlaService.get_sla_summary_report(current_user, db)
