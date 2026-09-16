"""SLA policy endpoints. Kept thin: each route delegates straight to the crud layer."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from src.constants.role import Role
from src.crud.sla_policy import SlaPolicyCRUD
from src.database import get_session
from src.models.categories.basemodels.for_sqlmodels.sla_policy import (
    SlaPolicyResponse,
)
from src.models.categories.basemodels.response.base import MessageResponse
from src.models.categories.basemodels.response.sla import SlaPoliciesResponse
from src.models.categories.sqlmodels.sla_policy import (
    SlaPolicyCreate,
    SlaPolicyUpdate,
)
from src.utils.current_user import CurrentUser, require_role

router = APIRouter(prefix="/sla-policy", tags=["sla-policy"])


class SlaPolicyController:
    """HTTP concerns only: status codes, 404s, query-parameter validation."""

    @staticmethod
    @router.get(
        "/",
        response_model=SlaPoliciesResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_policies(
        skip: int = Query(0, ge=0),
        limit: int = Query(100, ge=1, le=1000),
        department_id: Optional[str] = Query(None),
        request_category_id: Optional[str] = Query(None),
        is_active: Optional[bool] = Query(None),
        _: CurrentUser = Depends(require_role(Role.STAFF, Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        return await SlaPolicyCRUD.read_policies(
            skip=skip,
            limit=limit,
            db=db,
            department_id=department_id,
            request_category_id=request_category_id,
            is_active=is_active,
        )

    @staticmethod
    @router.get(
        "/{policy_id}",
        response_model=SlaPolicyResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_policy(
        policy_id: str,
        _: CurrentUser = Depends(require_role(Role.STAFF, Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        policy = await SlaPolicyCRUD.read_policy(policy_id, db)
        if policy is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "sla-policy-not-found")
        return policy

    @staticmethod
    @router.post(
        "/",
        response_model=SlaPolicyResponse,
        status_code=status.HTTP_200_OK,
    )
    async def create_policy(
        data: SlaPolicyCreate,
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        return await SlaPolicyCRUD.create_policy(data, db)

    @staticmethod
    @router.patch(
        "/{policy_id}",
        response_model=SlaPolicyResponse,
        status_code=status.HTTP_200_OK,
    )
    async def update_policy(
        policy_id: str,
        data: SlaPolicyUpdate,
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        policy = await SlaPolicyCRUD.update_policy(policy_id, data, db)
        if policy is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "sla-policy-not-found")
        return policy

    @staticmethod
    @router.delete(
        "/{policy_id}",
        response_model=MessageResponse,
        status_code=status.HTTP_200_OK,
    )
    async def delete_policy(
        policy_id: str,
        _: CurrentUser = Depends(require_role(Role.ADMINISTRATOR)),
        db: AsyncSession = Depends(get_session),
    ):
        if not await SlaPolicyCRUD.delete_policy(policy_id, db):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "sla-policy-not-found")
        return MessageResponse(message="sla-policy-deleted")
