"""Request endpoints. Kept thin: each route delegates straight to the crud layer."""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from src.constants.notification_event_type import NotificationEventType
from src.constants.request_sort_field import RequestSortField
from src.constants.resolution_status import ResolutionStatus
from src.constants.review_status import ReviewStatus
from src.constants.role import Role
from src.constants.sla_status import SlaStatus
from src.crud.request import RequestCRUD
from src.crud.request_department_assignment_history import (
    RequestDepartmentAssignmentHistoryCRUD,
)
from src.crud.request_notification import RequestNotificationCRUD
from src.crud.request_resolution_status_history import (
    RequestResolutionStatusHistoryCRUD,
)
from src.crud.request_review_status_history import RequestReviewStatusHistoryCRUD
from src.database import get_session
from src.models.categories.basemodels.for_sqlmodels.incident import IncidentResponse
from src.models.categories.basemodels.for_sqlmodels.request import RequestResponse
from src.models.categories.basemodels.response.base import MessageResponse
from src.models.categories.basemodels.response.request import RequestsResponse
from src.models.categories.basemodels.response.request_history import (
    RequestCombinedHistoryResponse,
    RequestDepartmentAssignmentHistoriesResponse,
    RequestResolutionStatusHistoriesResponse,
    RequestReviewStatusHistoriesResponse,
)
from src.models.categories.basemodels.response.request_notification import (
    RequestNotificationsResponse,
)
from src.models.categories.basemodels.response.sla import (
    SlaStatusResponse,
    SlaViolationsResponse,
)
from src.models.categories.basemodels.response.task import TaskEnqueuedResponse
from src.models.categories.sqlmodels.request import RequestCreate, RequestUpdate
from src.services import incident_linking
from src.services.sla import SlaService
from src.tasks.categories.request import (
    classify_request_task,
    cron_open_request_summary,
    notify_request_created_task,
    notify_request_department_assigned_task,
    notify_request_status_changed_task,
)
from src.utils.current_user import CurrentUser, get_current_user, require_role

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/request", tags=["request"])


class LinkRequestBody(BaseModel):
    other_request_id: str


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
        sort_by: Optional[RequestSortField] = Query(default=None),
        sort_order: str = Query(default="desc", pattern="^(asc|desc)$"),
        unclassified: Optional[bool] = Query(
            default=None,
            description=(
                "True: only requests with no request_category_id yet (an "
                "operator's manual-triage queue). Mutually exclusive with "
                "request_category_id -- a request cannot both have no "
                "category and one specific category."
            ),
        ),
        is_spam: Optional[bool] = Query(
            default=None,
            description=(
                "True: only requests flagged as spam (automatically or by "
                "an operator correction). False: only requests not flagged. "
                "Omit to not filter on it at all."
            ),
        ),
        incident_id: Optional[str] = Query(
            default=None,
            description=(
                "Only requests linked to this incident -- the incident "
                "detail screen's own request list."
            ),
        ),
        is_suspicious: Optional[bool] = Query(
            default=None,
            description=(
                "True: only requests flagged suspicious (automatically or "
                "by an operator correction). False: only requests not "
                "flagged. Omit to not filter on it at all."
            ),
        ),
        current_user: CurrentUser = Depends(get_current_user),
        db: AsyncSession = Depends(get_session),
    ):
        if unclassified and request_category_id is not None:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "unclassified-conflicts-with-request-category-id",
            )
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
            sort_by=sort_by,
            sort_order=sort_order,
            unclassified=unclassified,
            is_spam=is_spam,
            is_suspicious=is_suspicious,
            incident_id=incident_id,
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
        "/sla/violations",
        response_model=SlaViolationsResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_sla_violations(
        skip: int = Query(0, ge=0),
        limit: int = Query(100, ge=1, le=1000),
        status_filter: Optional[SlaStatus] = Query(None, alias="status"),
        department_id: Optional[str] = Query(None),
        request_category_id: Optional[str] = Query(None),
        current_user: CurrentUser = Depends(
            require_role(Role.STAFF, Role.ADMINISTRATOR)
        ),
        db: AsyncSession = Depends(get_session),
    ):
        return await SlaService.get_sla_violations(
            current_user=current_user,
            db=db,
            skip=skip,
            limit=limit,
            status_filter=status_filter,
            department_id=department_id,
            request_category_id=request_category_id,
        )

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
    @router.get(
        "/{request_id}/sla",
        response_model=SlaStatusResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_request_sla(
        request_id: str,
        current_user: CurrentUser = Depends(
            require_role(Role.STAFF, Role.ADMINISTRATOR)
        ),
        db: AsyncSession = Depends(get_session),
    ):
        request = await RequestCRUD.read_request(request_id, db, current_user)
        if request is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "request-not-found")
        sla_status = await SlaService.calculate_request_sla(request_id, db)
        if sla_status is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "request-not-found")
        return sla_status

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
        request = await RequestCRUD.create_request(data, db)
        try:
            await notify_request_created_task.kiq(request.id)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Failed to enqueue notify_request_created_task for request %s: %s",
                request.id,
                exc,
            )
        try:
            await classify_request_task.kiq(request.id)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Failed to enqueue classify_request_task for request %s: %s",
                request.id,
                exc,
            )
        return request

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
        previous = await RequestCRUD.read_request(request_id, db, current_user)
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

        if previous:
            try:
                if (
                    data.department_id is not None
                    and data.department_id != previous.department_id
                ):
                    await notify_request_department_assigned_task.kiq(
                        request.id, data.department_id
                    )

                if (
                    data.resolution_status is not None
                    and data.resolution_status != previous.resolution_status
                ):
                    if data.resolution_status == ResolutionStatus.RESOLVED:
                        await notify_request_status_changed_task.kiq(
                            request.id,
                            NotificationEventType.STATUS_RESOLVED.value,
                            request.resolution_description,
                        )
                    elif data.resolution_status == ResolutionStatus.UNRESOLVED:
                        await notify_request_status_changed_task.kiq(
                            request.id,
                            NotificationEventType.STATUS_UNRESOLVED.value,
                            request.resolution_description,
                        )
                elif (
                    data.review_status is not None
                    and data.review_status != previous.review_status
                    and data.review_status == ReviewStatus.REJECTED
                ):
                    await notify_request_status_changed_task.kiq(
                        request.id,
                        NotificationEventType.STATUS_REJECTED.value,
                        request.resolution_description,
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Failed to enqueue milestone notification task for request %s: %s",
                    request.id,
                    exc,
                )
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

    @staticmethod
    @router.get(
        "/{request_id}/history/review/",
        response_model=RequestReviewStatusHistoriesResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_review_status_histories(
        request_id: str,
        skip: int = Query(0, ge=0),
        limit: int = Query(100, ge=1, le=1000),
        current_user: CurrentUser = Depends(
            require_role(Role.ADMINISTRATOR, Role.STAFF)
        ),
        db: AsyncSession = Depends(get_session),
    ):
        """Page through review-status transitions for a request."""
        if await RequestCRUD.read_request(request_id, db, current_user) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "request-not-found")
        return await RequestReviewStatusHistoryCRUD.read_review_status_histories(
            request_id, skip, limit, db
        )

    @staticmethod
    @router.get(
        "/{request_id}/history/resolution/",
        response_model=RequestResolutionStatusHistoriesResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_resolution_status_histories(
        request_id: str,
        skip: int = Query(0, ge=0),
        limit: int = Query(100, ge=1, le=1000),
        current_user: CurrentUser = Depends(
            require_role(Role.ADMINISTRATOR, Role.STAFF)
        ),
        db: AsyncSession = Depends(get_session),
    ):
        """Page through resolution-status transitions for a request."""
        if await RequestCRUD.read_request(request_id, db, current_user) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "request-not-found")
        return (
            await RequestResolutionStatusHistoryCRUD.read_resolution_status_histories(
                request_id, skip, limit, db
            )
        )

    @staticmethod
    @router.get(
        "/{request_id}/history/assignment/",
        response_model=RequestDepartmentAssignmentHistoriesResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_department_assignment_histories(
        request_id: str,
        skip: int = Query(0, ge=0),
        limit: int = Query(100, ge=1, le=1000),
        current_user: CurrentUser = Depends(
            require_role(Role.ADMINISTRATOR, Role.STAFF)
        ),
        db: AsyncSession = Depends(get_session),
    ):
        """Page through department reassignments for a request."""
        if await RequestCRUD.read_request(request_id, db, current_user) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "request-not-found")
        return await RequestDepartmentAssignmentHistoryCRUD.read_department_assignment_histories(
            request_id, skip, limit, db
        )

    @staticmethod
    @router.get(
        "/{request_id}/history/",
        response_model=RequestCombinedHistoryResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_combined_history(
        request_id: str,
        current_user: CurrentUser = Depends(
            require_role(Role.ADMINISTRATOR, Role.STAFF)
        ),
        db: AsyncSession = Depends(get_session),
    ):
        """Fetch all history tracks for a request in one shot."""
        if await RequestCRUD.read_request(request_id, db, current_user) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "request-not-found")
        return RequestCombinedHistoryResponse(
            review_status_histories=await RequestReviewStatusHistoryCRUD.read_all_by_request_id(
                request_id, db
            ),
            resolution_status_histories=await RequestResolutionStatusHistoryCRUD.read_all_by_request_id(
                request_id, db
            ),
            department_assignment_histories=await RequestDepartmentAssignmentHistoryCRUD.read_all_by_request_id(
                request_id, db
            ),
        )

    @staticmethod
    @router.get(
        "/{request_id}/notifications/",
        response_model=RequestNotificationsResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_request_notifications(
        request_id: str,
        skip: int = Query(0, ge=0),
        limit: int = Query(100, ge=1, le=1000),
        current_user: CurrentUser = Depends(
            require_role(Role.ADMINISTRATOR, Role.STAFF)
        ),
        db: AsyncSession = Depends(get_session),
    ):
        """Fetch notification attempts (audit trail) for a single request."""
        if await RequestCRUD.read_request(request_id, db, current_user) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "request-not-found")
        return await RequestNotificationCRUD.read_notifications(
            request_id, skip, limit, db
        )

    @staticmethod
    @router.post(
        "/{request_id}/link",
        response_model=IncidentResponse,
        status_code=status.HTTP_200_OK,
    )
    async def link_request(
        request_id: str,
        data: LinkRequestBody,
        current_user: CurrentUser = Depends(
            require_role(Role.STAFF, Role.ADMINISTRATOR)
        ),
        db: AsyncSession = Depends(get_session),
    ):
        """Manually group `request_id` and `data.other_request_id` under one
        Incident (issue #35 PR 1). See src/services/incident_linking.py for
        the full set of rules this enforces.
        """
        changed_by_staff_id = (
            current_user.id if current_user.role == Role.STAFF else None
        )
        changed_by_administrator_id = (
            current_user.id if current_user.role == Role.ADMINISTRATOR else None
        )
        return await incident_linking.link_requests(
            request_id,
            data.other_request_id,
            db,
            current_user,
            changed_by_staff_id=changed_by_staff_id,
            changed_by_administrator_id=changed_by_administrator_id,
        )

    @staticmethod
    @router.post(
        "/{request_id}/unlink",
        response_model=MessageResponse,
        status_code=status.HTTP_200_OK,
    )
    async def unlink_request(
        request_id: str,
        current_user: CurrentUser = Depends(
            require_role(Role.STAFF, Role.ADMINISTRATOR)
        ),
        db: AsyncSession = Depends(get_session),
    ):
        """Detach `request_id` from its Incident, if it has one."""
        changed_by_staff_id = (
            current_user.id if current_user.role == Role.STAFF else None
        )
        changed_by_administrator_id = (
            current_user.id if current_user.role == Role.ADMINISTRATOR else None
        )
        await incident_linking.unlink_request(
            request_id,
            db,
            current_user,
            changed_by_staff_id=changed_by_staff_id,
            changed_by_administrator_id=changed_by_administrator_id,
        )
        return MessageResponse(message="request-unlinked")
