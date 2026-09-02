"""RequestCategory endpoints. Kept thin: each route delegates straight to the
crud layer.
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from src.constants.role import Role
from src.crud.request_category import RequestCategoryCRUD
from src.database import get_session
from src.models.categories.basemodels.for_sqlmodels.request_category import (
    RequestCategoryResponse,
)
from src.models.categories.basemodels.response.base import MessageResponse
from src.models.categories.basemodels.response.request_category import (
    RequestCategoriesResponse,
)
from src.models.categories.sqlmodels.request_category import (
    RequestCategoryCreate,
    RequestCategoryUpdate,
)
from src.utils.current_user import CurrentUser, require_role

router = APIRouter(prefix="/request_category", tags=["request_category"])


class RequestCategoryController:
    """HTTP concerns only: status codes, 404s, query-parameter validation."""

    @staticmethod
    @router.get(
        "/",
        response_model=RequestCategoriesResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_request_categories(
        skip: int = Query(0, ge=0),
        limit: int = Query(100, ge=1, le=1000),
        db: AsyncSession = Depends(get_session),
    ):
        return await RequestCategoryCRUD.read_request_categories(skip, limit, db)

    @staticmethod
    @router.get(
        "/{request_category_id}",
        response_model=RequestCategoryResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_request_category(
        request_category_id: str,
        db: AsyncSession = Depends(get_session),
    ):
        request_category = await RequestCategoryCRUD.read_request_category(
            request_category_id, db
        )
        if request_category is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "requestcategory-not-found")
        return request_category

    @staticmethod
    @router.post(
        "/",
        response_model=RequestCategoryResponse,
        status_code=status.HTTP_200_OK,
    )
    async def create_request_category(
        data: RequestCategoryCreate,
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        return await RequestCategoryCRUD.create_request_category(data, db)

    @staticmethod
    @router.patch(
        "/{request_category_id}",
        response_model=RequestCategoryResponse,
        status_code=status.HTTP_200_OK,
    )
    async def update_request_category(
        request_category_id: str,
        data: RequestCategoryUpdate,
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        request_category = await RequestCategoryCRUD.update_request_category(
            request_category_id, data, db
        )
        if request_category is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "requestcategory-not-found")
        return request_category

    @staticmethod
    @router.delete(
        "/{request_category_id}",
        response_model=MessageResponse,
        status_code=status.HTTP_200_OK,
    )
    async def delete_request_category(
        request_category_id: str,
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        if not await RequestCategoryCRUD.delete_request_category(
            request_category_id, db
        ):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "requestcategory-not-found")
        return MessageResponse(message="requestcategory-deleted")
