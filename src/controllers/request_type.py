"""RequestType endpoints. Kept thin: each route delegates straight to the crud
layer.
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from src.constants.role import Role
from src.crud.request_type import RequestTypeCRUD
from src.database import get_session
from src.models.categories.basemodels.for_sqlmodels.request_type import (
    RequestTypeResponse,
)
from src.models.categories.basemodels.response.base import MessageResponse
from src.models.categories.basemodels.response.request_type import (
    RequestTypesResponse,
)
from src.models.categories.sqlmodels.request_type import (
    RequestTypeCreate,
    RequestTypeUpdate,
)
from src.utils.current_user import CurrentUser, require_role

router = APIRouter(prefix="/request_type", tags=["request_type"])


class RequestTypeController:
    """HTTP concerns only: status codes, 404s, query-parameter validation."""

    @staticmethod
    @router.get(
        "/",
        response_model=RequestTypesResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_request_types(
        skip: int = Query(0, ge=0),
        limit: int = Query(100, ge=1, le=1000),
        db: AsyncSession = Depends(get_session),
    ):
        return await RequestTypeCRUD.read_request_types(skip, limit, db)

    @staticmethod
    @router.get(
        "/{request_type_id}",
        response_model=RequestTypeResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_request_type(
        request_type_id: str,
        db: AsyncSession = Depends(get_session),
    ):
        request_type = await RequestTypeCRUD.read_request_type(request_type_id, db)
        if request_type is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "requesttype-not-found")
        return request_type

    @staticmethod
    @router.post(
        "/",
        response_model=RequestTypeResponse,
        status_code=status.HTTP_200_OK,
    )
    async def create_request_type(
        data: RequestTypeCreate,
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        return await RequestTypeCRUD.create_request_type(data, db)

    @staticmethod
    @router.patch(
        "/{request_type_id}",
        response_model=RequestTypeResponse,
        status_code=status.HTTP_200_OK,
    )
    async def update_request_type(
        request_type_id: str,
        data: RequestTypeUpdate,
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        request_type = await RequestTypeCRUD.update_request_type(
            request_type_id, data, db
        )
        if request_type is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "requesttype-not-found")
        return request_type

    @staticmethod
    @router.delete(
        "/{request_type_id}",
        response_model=MessageResponse,
        status_code=status.HTTP_200_OK,
    )
    async def delete_request_type(
        request_type_id: str,
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        if not await RequestTypeCRUD.delete_request_type(request_type_id, db):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "requesttype-not-found")
        return MessageResponse(message="requesttype-deleted")
