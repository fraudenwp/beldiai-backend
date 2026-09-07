"""Petition endpoints. Kept thin: each route delegates straight to the crud
layer. Nested under /request since a petition belongs to exactly one request.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from src.constants.role import Role
from src.crud.petition import PetitionCRUD
from src.database import get_session
from src.models.categories.basemodels.for_sqlmodels.petition import PetitionResponse
from src.models.categories.sqlmodels.petition import PetitionUpdate
from src.utils.current_user import CurrentUser, get_current_user, require_role

router = APIRouter(prefix="/request", tags=["petition"])


class PetitionController:
    """HTTP concerns only: status codes, 404s."""

    @staticmethod
    @router.post(
        "/{request_id}/petition",
        response_model=PetitionResponse,
        status_code=status.HTTP_200_OK,
    )
    async def generate_petition(
        request_id: str,
        current_user: CurrentUser = Depends(
            require_role(Role.STAFF, Role.ADMINISTRATOR)
        ),
        db: AsyncSession = Depends(get_session),
    ):
        petition = await PetitionCRUD.generate_petition(request_id, db, current_user)
        if petition is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "request-not-found")
        return petition

    @staticmethod
    @router.get(
        "/{request_id}/petition",
        response_model=PetitionResponse,
        status_code=status.HTTP_200_OK,
    )
    async def read_petition(
        request_id: str,
        current_user: CurrentUser = Depends(get_current_user),
        db: AsyncSession = Depends(get_session),
    ):
        petition = await PetitionCRUD.read_petition(request_id, db, current_user)
        if petition is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "petition-not-found")
        return petition

    @staticmethod
    @router.patch(
        "/{request_id}/petition",
        response_model=PetitionResponse,
        status_code=status.HTTP_200_OK,
    )
    async def update_petition(
        request_id: str,
        data: PetitionUpdate,
        current_user: CurrentUser = Depends(
            require_role(Role.STAFF, Role.ADMINISTRATOR)
        ),
        db: AsyncSession = Depends(get_session),
    ):
        petition = await PetitionCRUD.update_petition(
            request_id, data, db, current_user
        )
        if petition is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "petition-not-found")
        return petition
