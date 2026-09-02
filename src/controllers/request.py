"""Request endpoints. Kept thin: each route delegates straight to the crud layer."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from src.constants.resolution_status import ResolutionStatus
from src.constants.review_status import ReviewStatus
from src.constants.role import Role
from src.crud.request import RequestCRUD
from src.database import get_session
from src.models.categories.basemodels.for_sqlmodels.request import RequestResponse
from src.models.categories.basemodels.response.base import MessageResponse
from src.models.categories.basemodels.response.request import RequestsResponse
from src.models.categories.basemodels.response.task import TaskEnqueuedResponse
from src.models.categories.sqlmodels.request import RequestCreate, RequestUpdate
from src.tasks.categories.request import (
    cron_open_request_summary,
    notify_request_created_task,
)
from src.utils.current_user import CurrentUser, get_current_user, require_role

router = APIRouter(prefix="/request", tags=["request"])


class RequestController:
    """HTTP concerns only: status codes, 404s, query-parameter validation."""

    @staticmethod
    @router.get(
        "/",
        response_model=RequestsResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_requests(
        skip: int = Query(0, ge=0),
        limit: int = Query(100, ge=1, le=1000),
        department_id: Optional[str] = Query(default=None),
        request_category_id: Optional[str] = Query(default=None),
        request_type_id: Optional[str] = Query(default=None),
        review_status: Optional[ReviewStatus] = Query(default=None),
        resolution_status: Optional[ResolutionStatus] = Query(default=None),
        current_user: CurrentUser = Depends(get_current_user),
        db: AsyncSession = Depends(get_session),
    ):
        return await RequestCRUD.read_requests(
            skip,
            limit,
            db,
            current_user,
            department_id=department_id,
            request_category_id=request_category_id,
            request_type_id=request_type_id,
            review_status=review_status,
            resolution_status=resolution_status,
        )

    @staticmethod
    @router.get(
        "/tracking/{tracking_code}",
        response_model=RequestResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_request_by_tracking_code(
        tracking_code: str,
        db: AsyncSession = Depends(get_session),
    ):
        request = await RequestCRUD.read_request_by_tracking_code(tracking_code, db)
        if request is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "request-not-found")
        return request

    @staticmethod
    @router.get(
        "/{request_id}",
        response_model=RequestResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_request(
        request_id: str,
        current_user: CurrentUser = Depends(get_current_user),
        db: AsyncSession = Depends(get_session),
    ):
        request = await RequestCRUD.read_request(request_id, db, current_user)
        if request is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "request-not-found")
        return request

    @staticmethod
    @router.post(
        "/",
        response_model=RequestResponse,
        status_code=status.HTTP_200_OK,
    )
    async def create_request(
        data: RequestCreate,
        db: AsyncSession = Depends(get_session),
    ):
        return await RequestCRUD.create_request(data, db)

    @staticmethod
    @router.patch(
        "/{request_id}",
        response_model=RequestResponse,
        status_code=status.HTTP_200_OK,
    )
    async def update_request(
        request_id: str,
        data: RequestUpdate,
        current_user: CurrentUser = Depends(
            require_role(Role.STAFF, Role.ADMINISTRATOR)
        ),
        db: AsyncSession = Depends(get_session),
    ):
        changed_by_staff_id = (
            current_user.id if current_user.role == Role.STAFF else None
        )
        changed_by_administrator_id = (
            current_user.id if current_user.role == Role.ADMINISTRATOR else None
        )
        request = await RequestCRUD.update_request(
            request_id,
            data,
            db,
            current_user,
            changed_by_staff_id=changed_by_staff_id,
            changed_by_administrator_id=changed_by_administrator_id,
        )
        if request is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "request-not-found")
        return request

    @staticmethod
    @router.delete(
        "/{request_id}",
        response_model=MessageResponse,
        status_code=status.HTTP_200_OK,
    )
    async def delete_request(
        request_id: str,
        current_user: CurrentUser = Depends(
            require_role(Role.CITIZEN, Role.ADMINISTRATOR)
        ),
        db: AsyncSession = Depends(get_session),
    ):
        if not await RequestCRUD.delete_request(request_id, db, current_user):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "request-not-found")
        return MessageResponse(message="request-deleted")

    @staticmethod
    @router.post(
        "/notify/{request_id}",
        response_model=TaskEnqueuedResponse,
        status_code=status.HTTP_200_OK,
    )
    async def enqueue_request_notification(
        request_id: str,
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        """Hand the citizen notification to the worker.

        Returns as soon as the message is queued -- watch the worker logs for
        the task_id to see it run.
        """
        if not await RequestCRUD.request_exists(request_id, db):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "request-not-found")

        task = await notify_request_created_task.kiq(request_id)
        return TaskEnqueuedResponse(task_id=task.task_id, message="task-enqueued")

    @staticmethod
    @router.post(
        "/open_summary/",
        response_model=TaskEnqueuedResponse,
        status_code=status.HTTP_200_OK,
    )
    async def enqueue_open_request_summary(
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
    ):
        """Run the daily summary now instead of waiting for its 08:00 cron.

        Goes onto broker_schedule, the same stream the scheduler dispatches to,
        so this exercises the scheduled-task path end to end.
        """
        task = await cron_open_request_summary.kiq()
        return TaskEnqueuedResponse(task_id=task.task_id, message="task-enqueued")
