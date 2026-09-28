"""Manual incident linking (issue #35 PR 1): an operator explicitly grouping
duplicate/related requests under one Incident, or separating one that was
linked in error.

The heavier judgment calls live here rather than in IncidentCRUD/RequestCRUD
(see README's Layers section) -- validating both requests, deciding whether
a new Incident is needed or an existing one is reused, and writing the
IncidentLinkHistory audit trail are not plain database access.

Automatic candidate detection (suggesting requests to link) is PR 2's scope,
not this module's: link_requests only ever runs for a pair an operator
picked by hand, and the IncidentLinkHistory rows it writes are always
LINKED/UNLINKED, never SUGGESTED/REJECTED (see IncidentLinkAction's own
docstring).
"""

from datetime import datetime
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import insert, select, update
from starlette import status

from src.constants.incident_link_action import IncidentLinkAction
from src.crud.incident import IncidentCRUD
from src.crud.request import RequestCRUD
from src.models.categories.basemodels.for_sqlmodels.incident import IncidentResponse
from src.models.categories.basemodels.for_sqlmodels.request import RequestResponse
from src.models.categories.sqlmodels.incident import Incident
from src.models.categories.sqlmodels.incident_link_history import IncidentLinkHistory
from src.models.categories.sqlmodels.request import Request
from src.utils.current_user import CurrentUser


def _ensure_linkable(request: RequestResponse) -> None:
    """A spam or still-uncategorized request cannot anchor or join an
    Incident -- there is nothing meaningful to group it by yet, and a spam
    verdict means it should not be routed anywhere at all.

    is_suspicious deliberately does not block linking: nothing sets it
    automatically any more (see hybrid_classification's
    _SUSPICIOUS_DETECTION_ENABLED), so it only ever marks a request an
    operator flagged for a second look -- and that operator grouping it with
    its duplicates is exactly the second look.
    """
    if request.is_spam:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "request-not-linkable"
        )
    if request.request_category_id is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "request-uncategorized"
        )


async def link_requests(
    request_id: str,
    other_request_id: str,
    db: AsyncSession,
    current_user: CurrentUser,
    changed_by_staff_id: Optional[str] = None,
    changed_by_administrator_id: Optional[str] = None,
) -> IncidentResponse:
    """Link two requests into the same Incident.

    Both requests are read through RequestCRUD in the caller's own scope
    (RequestCRUD._visibility_conditions), so a staff member cannot link a
    request outside their own department -- the same guarantee every other
    request read already gets. Because any Incident this function reaches
    is only ever discovered through an already-scoped Request, it is safe
    to read it back with IncidentCRUD.read_incident_unscoped afterwards.
    """
    if request_id == other_request_id:
        # Without this the "neither side is linked yet" branch below happily
        # creates an Incident holding one request and writes two identical
        # LINKED rows for it.
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "same-request")

    request = await RequestCRUD.read_request(request_id, db, current_user)
    other_request = await RequestCRUD.read_request(other_request_id, db, current_user)
    if request is None or other_request is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "request-not-found")

    _ensure_linkable(request)
    _ensure_linkable(other_request)
    if request.request_category_id != other_request.request_category_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "category-mismatch")
    if request.department_id != other_request.department_id:
        # An Incident belongs to exactly one department (that is what makes it
        # visible to that department's staff and nobody else), so grouping two
        # requests routed to different departments would leave one of them
        # inside an incident its own staff cannot see. An administrator who
        # really means to group them reassigns one first.
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "department-mismatch")

    if (
        request.incident_id is not None
        and request.incident_id == other_request.incident_id
    ):
        # Already linked to each other -- no-op, not an error.
        incident = await IncidentCRUD.read_incident_unscoped(request.incident_id, db)
        if incident is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "incident-not-found")
        return incident

    if request.incident_id is not None and other_request.incident_id is not None:
        # Both linked already, but to different incidents -- merging two
        # incidents into one is out of this PR's scope.
        raise HTTPException(status.HTTP_409_CONFLICT, "incident-merge-not-supported")

    changed_by = {
        "changed_by_staff_id": changed_by_staff_id,
        "changed_by_administrator_id": changed_by_administrator_id,
    }

    if request.incident_id is None and other_request.incident_id is None:
        # Neither request is linked yet -- Incident.department_id is
        # NOT NULL (it is the row's identity, see the model docstring), so
        # an unrouted request cannot anchor a brand-new Incident.
        if request.department_id is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "request-not-routed"
            )
        incident = await IncidentCRUD.create_from_request(
            request.request_category_id, request.department_id, db, commit=False
        )
        await db.execute(
            update(Request)
            .where(Request.id.in_([request.id, other_request.id]))
            .values(incident_id=incident.id)
        )
        await db.execute(
            insert(IncidentLinkHistory).values(
                [
                    {
                        "incident_id": incident.id,
                        "request_id": request.id,
                        "action": IncidentLinkAction.LINKED,
                        **changed_by,
                    },
                    {
                        "incident_id": incident.id,
                        "request_id": other_request.id,
                        "action": IncidentLinkAction.LINKED,
                        **changed_by,
                    },
                ]
            )
        )
        await db.commit()
        return incident

    # Exactly one side already has an incident -- attach the other one to it.
    if request.incident_id is not None:
        existing_incident_id = request.incident_id
        newly_linked_request_id = other_request.id
    else:
        existing_incident_id = other_request.incident_id
        newly_linked_request_id = request.id

    await db.execute(
        update(Request)
        .where(Request.id == newly_linked_request_id)
        .values(incident_id=existing_incident_id)
    )
    await db.execute(
        insert(IncidentLinkHistory).values(
            incident_id=existing_incident_id,
            request_id=newly_linked_request_id,
            action=IncidentLinkAction.LINKED,
            **changed_by,
        )
    )
    await db.commit()
    incident = await IncidentCRUD.read_incident_unscoped(existing_incident_id, db)
    if incident is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "incident-not-found")
    return incident


async def unlink_request(
    request_id: str,
    db: AsyncSession,
    current_user: CurrentUser,
    changed_by_staff_id: Optional[str] = None,
    changed_by_administrator_id: Optional[str] = None,
) -> None:
    """Detach a request from its Incident.

    An incident exists to group requests, so it is closed (soft-deleted) once
    it would be left holding fewer than two: the last remaining request is
    detached too, with its own UNLINKED row, rather than leaving a one-request
    "group" in the operator's incident list.
    """
    request = await RequestCRUD.read_request(request_id, db, current_user)
    if request is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "request-not-found")
    if request.incident_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "request-not-linked")

    incident_id = request.incident_id
    changed_by = {
        "changed_by_staff_id": changed_by_staff_id,
        "changed_by_administrator_id": changed_by_administrator_id,
    }
    unlinked_ids = [request.id]

    remaining = (
        (
            await db.execute(
                select(Request.id).where(
                    Request.incident_id == incident_id,
                    Request.id != request.id,
                    Request.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    if len(remaining) == 1:
        unlinked_ids.append(remaining[0])

    await db.execute(
        update(Request).where(Request.id.in_(unlinked_ids)).values(incident_id=None)
    )
    await db.execute(
        insert(IncidentLinkHistory).values(
            [
                {
                    "incident_id": incident_id,
                    "request_id": unlinked_id,
                    "action": IncidentLinkAction.UNLINKED,
                    **changed_by,
                }
                for unlinked_id in unlinked_ids
            ]
        )
    )
    if len(remaining) <= 1:
        await db.execute(
            update(Incident)
            .where(Incident.id == incident_id, Incident.deleted_at.is_(None))
            .values(deleted_at=datetime.now())
        )
    await db.commit()
