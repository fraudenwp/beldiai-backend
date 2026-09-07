"""Data access layer: async database operations for the petition table."""

from typing import Optional

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.sql import insert, select, update
from starlette import status

from src.crud.request import RequestCRUD, _constraint_name
from src.models.categories.basemodels.for_sqlmodels.petition import PetitionResponse
from src.models.categories.sqlmodels.petition import Petition, PetitionUpdate
from src.models.categories.sqlmodels.request import Request
from src.utils.current_user import CurrentUser
from src.utils.petition_template import render_petition_text

# Maps the unique index that rejected a write to the i18n key the client shows
_CONFLICT_DETAILS = {
    "ix_petition_request_id": "petition-already-exists",
}


def _conflict(error: IntegrityError) -> HTTPException:
    """Name the column whose unique index rejected the write."""
    detail = _CONFLICT_DETAILS.get(_constraint_name(error), "petition-already-exists")
    return HTTPException(status.HTTP_409_CONFLICT, detail)


class PetitionCRUD:
    """Every read filters out soft-deleted rows. A petition has no delete
    endpoint of its own -- it only disappears when its request does.
    """

    @staticmethod
    async def _visible_conditions(
        request_id: str, current_user: CurrentUser, db: AsyncSession
    ) -> list:
        """WHERE conditions scoping `request_id` to what this caller may
        reach -- the same clause generate/read/update all need.
        """
        conditions = [Request.id == request_id, Request.deleted_at.is_(None)]
        conditions += await RequestCRUD._visibility_conditions(current_user, db)
        return conditions

    @staticmethod
    async def _find_request(
        request_id: str, db: AsyncSession, current_user: CurrentUser
    ) -> Optional[Request]:
        """Load a request in this caller's scope, with `user` eager-loaded.

        request_type/request_category/department are already lazy="selectin"
        on Request; user is not (most reads never need it), so the template
        renderer's one extra dependency is loaded explicitly here.
        """
        conditions = await PetitionCRUD._visible_conditions(
            request_id, current_user, db
        )
        result = await db.execute(
            select(Request).options(selectinload(Request.user)).where(*conditions)
        )
        return result.scalars().one_or_none()

    @staticmethod
    async def generate_petition(
        request_id: str, db: AsyncSession, current_user: CurrentUser
    ) -> Optional[PetitionResponse]:
        """Render a request into a formal petition and store it.

        One petition per request -- ix_petition_request_id enforces that a
        second attempt is a 409, never a silent overwrite of the first.
        """
        request = await PetitionCRUD._find_request(request_id, db, current_user)
        if request is None:
            return None

        content = render_petition_text(request)
        try:
            result = await db.execute(
                insert(Petition)
                .values(request_id=request_id, content=content)
                .returning(Petition)
            )
            petition = result.scalars().one()
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise _conflict(error) from error
        return PetitionResponse.model_validate(petition)

    @staticmethod
    async def read_petition(
        request_id: str, db: AsyncSession, current_user: CurrentUser
    ) -> Optional[PetitionResponse]:
        """A missing request, an out-of-scope request, and a request with no
        petition yet all resolve to the same None from one query -- no
        branching that could leak which case it was.
        """
        conditions = await PetitionCRUD._visible_conditions(
            request_id, current_user, db
        )
        result = await db.execute(
            select(Petition)
            .join(Request, Petition.request_id == Request.id)
            .where(Petition.deleted_at.is_(None), *conditions)
        )
        petition = result.scalars().one_or_none()
        return PetitionResponse.model_validate(petition) if petition else None

    @staticmethod
    async def update_petition(
        request_id: str,
        data: PetitionUpdate,
        db: AsyncSession,
        current_user: CurrentUser,
    ) -> Optional[PetitionResponse]:
        # exclude_unset keeps PATCH semantics: only provided fields are written
        payload = data.model_dump(exclude_unset=True)
        if not payload:
            return await PetitionCRUD.read_petition(request_id, db, current_user)

        conditions = await PetitionCRUD._visible_conditions(
            request_id, current_user, db
        )
        visible_request_ids = select(Request.id).where(*conditions)

        try:
            result = await db.execute(
                update(Petition)
                .where(
                    Petition.request_id.in_(visible_request_ids),
                    Petition.deleted_at.is_(None),
                )
                .values(**payload)
                .returning(Petition)
            )
            petition = result.scalars().one_or_none()
            await db.commit()
        except IntegrityError as error:
            await db.rollback()
            raise _conflict(error) from error
        return PetitionResponse.model_validate(petition) if petition else None
