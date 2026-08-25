"""Request endpoints. Kept thin: each route delegates straight to the crud layer."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from src.constants.resolution_status import ResolutionStatus
from src.constants.review_status import ReviewStatus
from src.crud.request import RequestCRUD
from src.database import get_session
from src.models.categories.basemodels.for_sqlmodels.request import RequestResponse
from src.models.categories.basemodels.response.base import MessageResponse
from src.models.categories.basemodels.response.request import RequestsResponse
from src.models.categories.sqlmodels.request import RequestCreate, RequestUpdate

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
        db: AsyncSession = Depends(get_session),
    ):
        return await RequestCRUD.read_requests(
            skip,
            limit,
            db,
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
    async def read_request(request_id: str, db: AsyncSession = Depends(get_session)):
        request = await RequestCRUD.read_request(request_id, db)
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
        db: AsyncSession = Depends(get_session),
    ):
        request = await RequestCRUD.update_request(request_id, data, db)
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
        db: AsyncSession = Depends(get_session),
    ):
        if not await RequestCRUD.delete_request(request_id, db):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "request-not-found")
        return MessageResponse(message="request-deleted")
