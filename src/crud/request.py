"""Data access layer: async database operations for the request table."""

from datetime import datetime
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import and_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func, insert, select, update
from starlette import status

from src.constants.classifier_name import ClassifierName
from src.constants.request_sort_field import RequestSortField
from src.constants.resolution_status import ResolutionStatus
from src.constants.review_status import ReviewStatus
from src.constants.role import Role
from src.models.categories.basemodels.for_sqlmodels.request import RequestResponse
from src.models.categories.basemodels.response.request import RequestsResponse
from src.models.categories.sqlmodels.department_staff import DepartmentStaff
from src.models.categories.sqlmodels.request import (
    Request,
    RequestCreate,
    RequestUpdate,
)
from src.models.categories.sqlmodels.request_classification_history import (
    RequestClassificationHistory,
)
from src.models.categories.sqlmodels.request_department_assignment_history import (
    RequestDepartmentAssignmentHistory,
)
from src.models.categories.sqlmodels.request_priority_history import (
    RequestPriorityHistory,
)
from src.models.categories.sqlmodels.request_resolution_status_history import (
    RequestResolutionStatusHistory,
)
from src.models.categories.sqlmodels.request_review_status_history import (
    RequestReviewStatusHistory,
)
from src.services.priority_scoring import PRIORITY_SCALE
from src.utils.current_user import CurrentUser
from src.utils.tracking_code import generate_tracking_code

_TRACKING_CODE_CONSTRAINT = "ix_request_tracking_code"
_MAX_TRACKING_CODE_ATTEMPTS = 5

_FOREIGN_KEY_DETAILS = {
    "request_user_id_fkey": "user-not-found",
    "request_request_type_id_fkey": "request-type-not-found",
    "request_request_category_id_fkey": "request-category-not-found",
    "request_department_id_fkey": "department-not-found",
}

# A status change is journalled to the table that tracks that particular status
_STATUS_HISTORY = {
    "review_status": RequestReviewStatusHistory,
    "resolution_status": RequestResolutionStatusHistory,
}


def _constraint_name(error: IntegrityError) -> Optional[str]:
    return getattr(getattr(error.orig, "diag", None), "constraint_name", None)


def _invalid_reference(error: IntegrityError) -> HTTPException:
    """Name the row a violated foreign key was pointing at."""
    detail = _FOREIGN_KEY_DETAILS.get(_constraint_name(error), "request-invalid")
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail)


class RequestCRUD:
    """Every read filters out soft-deleted rows; deletes only stamp deleted_at."""

    @staticmethod
    async def _read_one(condition, db: AsyncSession) -> Optional[RequestResponse]:
        result = await db.execute(
            select(Request).where(condition, Request.deleted_at.is_(None))
        )
        request = result.scalars().one_or_none()
        return RequestResponse.model_validate(request) if request else None

    @staticmethod
    async def _visibility_conditions(
        current_user: CurrentUser, db: AsyncSession
    ) -> list:
        """Extra WHERE conditions enforcing what this caller may see or touch.

        Administrators get none (see everything); citizens are scoped to
        their own requests; staff to their own department's. A condition
        that can never match (rather than raising) lets a stale staff
        account fall through to "sees nothing" instead of a 500.
        """
        if current_user.role == Role.CITIZEN:
            return [Request.user_id == current_user.id]
        if current_user.role == Role.STAFF:
            staff = await db.get(DepartmentStaff, current_user.id)
            if staff is None:
                return [Request.id.is_(None)]
            return [Request.department_id == staff.department_id]
        return []

    @staticmethod
    async def create_request(data: RequestCreate, db: AsyncSession) -> RequestResponse:
        """Create a request filed by a signed-in citizen or guest.

        A guest (no user_id) must leave a way to be reached: at least one of
        guest_name/guest_email. tracking_code is generated here, never taken
        from the client; a collision is redrawn rather than surfaced.
        """
        if not data.user_id and not (data.guest_name or data.guest_email):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "guest-contact-required"
            )

        payload = data.model_dump()
        for _ in range(_MAX_TRACKING_CODE_ATTEMPTS):
            payload["tracking_code"] = generate_tracking_code()
            try:
                result = await db.execute(
                    insert(Request).values(**payload).returning(Request)
                )
            except IntegrityError as error:
                await db.rollback()
                if _constraint_name(error) == _TRACKING_CODE_CONSTRAINT:
                    continue  # the code collided; a freshly drawn one will not
                raise _invalid_reference(error) from error

            request = result.scalars().one()
            await db.commit()
            return RequestResponse.model_validate(request)

        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, "tracking-code-generation-failed"
        )

    @staticmethod
    async def read_request(
        request_id: str, db: AsyncSession, current_user: CurrentUser
    ) -> Optional[RequestResponse]:
        conditions = [Request.id == request_id]
        conditions += await RequestCRUD._visibility_conditions(current_user, db)
        return await RequestCRUD._read_one(and_(*conditions), db)

    @staticmethod
    async def read_request_by_tracking_code(
        tracking_code: str, db: AsyncSession
    ) -> Optional[RequestResponse]:
        """Guest-facing lookup: no account needed, just the code they were given."""
        return await RequestCRUD._read_one(Request.tracking_code == tracking_code, db)

    @staticmethod
    async def request_exists(request_id: str, db: AsyncSession) -> bool:
        """Existence check with no visibility scoping -- for internal/background
        uses (e.g. the notification task) that aren't a citizen/staff/admin
        request and have no current_user to scope against.
        """
        return await RequestCRUD._read_one(Request.id == request_id, db) is not None

    @staticmethod
    async def read_requests(
        skip: int,
        limit: int,
        db: AsyncSession,
        current_user: CurrentUser,
        department_id: Optional[str] = None,
        request_category_id: Optional[str] = None,
        request_type_id: Optional[str] = None,
        review_status: Optional[ReviewStatus] = None,
        resolution_status: Optional[ResolutionStatus] = None,
        sort_by: Optional[RequestSortField] = None,
        sort_order: str = "desc",
        unclassified: Optional[bool] = None,
        is_spam: Optional[bool] = None,
        is_suspicious: Optional[bool] = None,
        incident_id: Optional[str] = None,
    ) -> RequestsResponse:
        """Page through requests, optionally narrowed by any of the filters.

        Filters collapse into one .where(*conditions) call rather than chained
        .where()s, so this stays a single WHERE clause however many are active.

        `unclassified=True` adds request_category_id IS NULL -- an operator's
        "needs manual triage" queue (requests the hybrid classifier never
        assigned a category to). `unclassified=False` behaves the same as not
        passing it at all: this is a filter to add, not a NOT NULL toggle.
        Conflicts with `request_category_id` (a request can't both have no
        category and one specific category) are rejected by the controller
        before this is ever called, so this only applies the filter it was
        given.

        `is_spam`/`is_suspicious` both follow the same `Optional[bool]` shape
        as the other exact-match filters below (`is_spam=False` is a real,
        meaningful query -- "show me only the requests nobody flagged" --
        not "don't filter", so they belong in `supplied` alongside them
        rather than getting `unclassified`'s True-only special case).
        """
        supplied = {
            Request.department_id: department_id,
            Request.request_category_id: request_category_id,
            Request.request_type_id: request_type_id,
            Request.review_status: review_status,
            Request.resolution_status: resolution_status,
            Request.is_spam: is_spam,
            Request.is_suspicious: is_suspicious,
            # An incident's own request list: the operator screen reads it
            # through this filter rather than a nested route, so it gets the
            # same visibility scoping and pagination as every other list.
            Request.incident_id: incident_id,
        }
        conditions = [Request.deleted_at.is_(None)]
        conditions += await RequestCRUD._visibility_conditions(current_user, db)
        conditions += [
            column == value for column, value in supplied.items() if value is not None
        ]
        if unclassified is True:
            conditions.append(Request.request_category_id.is_(None))

        total = (
            await db.execute(
                select(func.count()).select_from(Request).where(*conditions)
            )
        ).scalar()

        # Default: newest first. This used to just be Request.id ascending
        # (UUIDv7 sorts by creation time, so the primary key index alone
        # gave a stable, chronological page for free) -- but that read
        # oldest-first, which is backwards for an operator triaging a
        # queue. sort_by lets the panel ask for a different column (e.g.
        # priority_score) while still defaulting to newest first.
        sort_column = {
            RequestSortField.CREATED_AT: Request.created_at,
            RequestSortField.PRIORITY_SCORE: Request.priority_score,
        }.get(sort_by, Request.created_at)
        # Ties (e.g. same priority_score) still resolve chronologically via
        # Request.id, so the page stays stable across requests.
        ascending = sort_order == "asc"
        order_by = sort_column.asc() if ascending else sort_column.desc()
        # Ties resolve in the direction that was asked for, so "oldest first"
        # does not silently return the newest of two equal rows first.
        tie_break = Request.id.asc() if ascending else Request.id.desc()

        result = await db.execute(
            select(Request)
            .where(*conditions)
            .order_by(order_by, tie_break)
            .offset(skip)
            .limit(limit)
        )
        requests = [RequestResponse.model_validate(row) for row in result.scalars()]
        return RequestsResponse(total=total, requests=requests)

    @staticmethod
    async def update_request(
        request_id: str,
        data: RequestUpdate,
        db: AsyncSession,
        current_user: CurrentUser,
        changed_by_staff_id: Optional[str] = None,
        changed_by_administrator_id: Optional[str] = None,
    ) -> Optional[RequestResponse]:
        """Partial update, restricted to staff/administrator (controller's
        Depends). Staff may only touch their own department's requests --
        that scope is folded into the WHERE clause so an out-of-scope id
        behaves exactly like a missing one.

        request_category_id, is_spam and is_suspicious are all plain columns
        on `payload` as far as the UPDATE itself is concerned, but each also
        gets its own RequestClassificationHistory(classifier_name=OPERATOR)
        row below when it actually changes -- a human correcting any of
        them is a classification event, not just a field edit, and worth
        its own audit trail entry the same way a department reassignment
        gets one. Before this, is_spam/is_suspicious had no such row at
        all: both have been PATCH-able since RequestUpdate gained the
        field, silently, with no way to tell a pipeline verdict apart from
        a later human correction.

        final_priority is not itself a Request column (Request only has
        priority_score), so unlike request_category_id/is_spam it cannot
        flow through the generic UPDATE unmodified -- it is translated to
        priority_score (level * PRIORITY_SCALE, the same conversion
        PriorityResult.priority_score applies) right here, before that
        UPDATE runs, so the rest of this method's shape stays the same as
        the two fields above it. RequestPriorityHistoryCRUD.record is not
        reused for the audit row below: it always writes a fresh
        base_priority-driven attempt, which is exactly what an operator
        correction is not (see RequestPriorityHistory's own docstring).
        """
        payload = data.model_dump(exclude_unset=True)
        requested_final_priority = payload.pop("final_priority", None)
        if requested_final_priority is not None:
            payload["priority_score"] = requested_final_priority * PRIORITY_SCALE
        changed_by = {
            "changed_by_staff_id": changed_by_staff_id,
            "changed_by_administrator_id": changed_by_administrator_id,
        }

        if not payload:
            return await RequestCRUD.read_request(request_id, db, current_user)

        # Read first: the history rows need the values being replaced.
        previous = await RequestCRUD.read_request(request_id, db, current_user)
        if previous is None:
            return None

        conditions = [Request.id == request_id, Request.deleted_at.is_(None)]
        conditions += await RequestCRUD._visibility_conditions(current_user, db)

        try:
            result = await db.execute(
                update(Request).where(*conditions).values(**payload).returning(Request)
            )
        except IntegrityError as error:
            await db.rollback()
            raise _invalid_reference(error) from error

        request = result.scalars().one_or_none()
        if request is None:
            # Soft-deleted, or out of this staff member's department
            await db.rollback()
            return None

        for field, history in _STATUS_HISTORY.items():
            if field in payload and payload[field] != getattr(previous, field):
                await db.execute(
                    insert(history).values(
                        request_id=request_id, status=payload[field], **changed_by
                    )
                )

        if (
            "department_id" in payload
            and payload["department_id"] != previous.department_id
            and payload["department_id"] is not None
        ):
            await db.execute(
                insert(RequestDepartmentAssignmentHistory).values(
                    request_id=request_id,
                    department_id=payload["department_id"],
                    **changed_by,
                )
            )

        if (
            "request_category_id" in payload
            and payload["request_category_id"] != previous.request_category_id
            and payload["request_category_id"] is not None
        ):
            # A human setting the category directly is a classification
            # event too (ClassifierName.OPERATOR), not just a plain field
            # update. overridden_by_* names the actor the same way
            # changed_by_* does, but unlike those histories exactly one of
            # the two must be set: ck_classification_history_operator_actor
            # rejects an OPERATOR row naming neither. The controller is what
            # guarantees it -- this endpoint only admits staff or
            # administrators, and each fills exactly one of the two ids.
            await db.execute(
                insert(RequestClassificationHistory).values(
                    request_id=request_id,
                    classifier_name=ClassifierName.OPERATOR,
                    predicted_category_id=payload["request_category_id"],
                    overridden_by_staff_id=changed_by_staff_id,
                    overridden_by_administrator_id=changed_by_administrator_id,
                )
            )

        if "is_spam" in payload and payload["is_spam"] != previous.is_spam:
            # Same reasoning as request_category_id just above -- a human
            # correcting Request.is_spam is a classification event, not a
            # plain field update, and until now this branch simply did not
            # exist: is_spam has been PATCH-able since RequestUpdate first
            # gained the field, with no audit trail at all. Unlike
            # request_category_id there is no "is not None" guard here --
            # is_spam is a plain bool, so `"is_spam" in payload` (this
            # endpoint uses exclude_unset=True) already means a real
            # True/False value was supplied, never a null "clear" state to
            # skip logging for.
            await db.execute(
                insert(RequestClassificationHistory).values(
                    request_id=request_id,
                    classifier_name=ClassifierName.OPERATOR,
                    overridden_is_spam=payload["is_spam"],
                    overridden_by_staff_id=changed_by_staff_id,
                    overridden_by_administrator_id=changed_by_administrator_id,
                )
            )

        if (
            "is_suspicious" in payload
            and payload["is_suspicious"] != previous.is_suspicious
        ):
            # Same reasoning as is_spam just above -- is_suspicious has been
            # PATCH-able (RequestUpdate.is_suspicious) since the pipeline
            # gained the field (issue #20 PR 6), with no audit trail at all
            # until now. Same "no is-not-None guard" reasoning too: a plain
            # bool, so its presence in `payload` already means a real
            # True/False value, never a null "clear" state to skip.
            await db.execute(
                insert(RequestClassificationHistory).values(
                    request_id=request_id,
                    classifier_name=ClassifierName.OPERATOR,
                    overridden_is_suspicious=payload["is_suspicious"],
                    overridden_by_staff_id=changed_by_staff_id,
                    overridden_by_administrator_id=changed_by_administrator_id,
                )
            )

        if (
            requested_final_priority is not None
            and payload["priority_score"] != previous.priority_score
        ):
            # Same reasoning as request_category_id/is_spam just above -- a
            # human correcting the priority level is a scoring event, not
            # just a field edit. Compared in score-space (priority_score),
            # not by converting previous.priority_score back to a level:
            # Request.priority_score defaults to 50.0 for a request the
            # pipeline never scored (spam, no category found, not yet
            # processed) -- not a multiple of 20, so round(50.0 / 20) would
            # silently collide with level 2 (round-half-to-even rounds 2.5
            # down to 2) and wrongly treat a genuine first-time correction
            # to level 2 as a no-op. Comparing the exact score values has no
            # such ambiguity. base_priority/predicted_urgency/confidence are
            # left unset (None): there is no model baseline this correction
            # was clipped from, see ck_priority_history_operator_actor and
            # this row shape's own docstring on RequestPriorityHistory.
            # final_priority is set (not left null) alongside
            # overridden_final_priority so a reader never has to know which
            # kind of row it is just to find out what the priority became.
            await db.execute(
                insert(RequestPriorityHistory).values(
                    request_id=request_id,
                    final_priority=requested_final_priority,
                    overridden_final_priority=requested_final_priority,
                    overridden_by_staff_id=changed_by_staff_id,
                    overridden_by_administrator_id=changed_by_administrator_id,
                )
            )

        await db.commit()
        return RequestResponse.model_validate(request)

    @staticmethod
    async def delete_request(
        request_id: str, db: AsyncSession, current_user: CurrentUser
    ) -> bool:
        """Soft delete. Citizens may only delete their own request;
        administrators may delete any (staff is excluded at the controller).
        """
        conditions = [Request.id == request_id, Request.deleted_at.is_(None)]
        if current_user.role == Role.CITIZEN:
            conditions.append(Request.user_id == current_user.id)

        stmt = (
            update(Request)
            .where(*conditions)
            .values(deleted_at=datetime.now())
            .returning(Request.id)
        )
        result = await db.execute(stmt)
        deleted_id = result.scalar()
        await db.commit()
        return deleted_id is not None
