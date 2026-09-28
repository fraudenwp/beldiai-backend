"""Background work for citizen requests."""

import asyncio
import logging
from datetime import datetime
from typing import Dict, List, Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func, insert, select, update
from taskiq import TaskiqDepends

from src.constants.classifier_name import ClassifierName
from src.constants.env import BELEDIYE_ADI
from src.constants.notification_channel import NotificationChannel
from src.constants.notification_event_type import NotificationEventType
from src.constants.notification_status import NotificationStatus
from src.constants.resolution_status import ResolutionStatus
from src.constants.sla_status import SlaStatus
from src.crud.request_classification_history import RequestClassificationHistoryCRUD
from src.crud.request_notification import RequestNotificationCRUD
from src.crud.request_priority_history import RequestPriorityHistoryCRUD
from src.database import get_task_session
from src.models.categories.sqlmodels.administrator import Administrator
from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.department_staff import DepartmentStaff
from src.models.categories.sqlmodels.request import Request
from src.models.categories.sqlmodels.request_category import RequestCategory
from src.models.categories.sqlmodels.request_department_assignment_history import (
    RequestDepartmentAssignmentHistory,
)
from src.models.categories.sqlmodels.sla_policy import SlaPolicy
from src.models.categories.sqlmodels.user import User
from src.services.email import EmailService
from src.services.hybrid_classification import HybridClassificationService
from src.services.priority_scoring import PriorityResult, score_priority
from src.services.sla import SlaService
from src.tasks.defaults import RETRYABLE
from src.tasks.taskiq_setup import broker, broker_schedule
from src.utils.email_templates import (
    render_department_assigned_email,
    render_request_created_email,
    render_resolution_status_email,
    render_sla_breach_email,
    render_sla_warning_email,
)

logger = logging.getLogger(__name__)


async def _deliver_request_notification(
    request: Request,
    event_type: NotificationEventType,
    idempotency_key: str,
    subject: str,
    body: str,
    db: AsyncSession,
) -> None:
    """Core delivery pipeline: handles anonymity, recipient resolution,
    idempotency checks, audit logging, and email dispatch.
    """
    if request.is_anonymous:
        await RequestNotificationCRUD.record_skipped(
            request_id=request.id,
            event_type=event_type,
            idempotency_key=idempotency_key,
            reason=(
                "Anonim talep: vatandaş kimlik ve iletişim bilgilerini "
                "gizlemeyi seçtiğinden bildirim gönderilmedi."
            ),
            db=db,
        )
        logger.info("Request %s is anonymous; notification skipped.", request.id)
        return

    recipient_email: Optional[str] = None
    if request.user_id:
        user = await db.get(User, request.user_id)
        if user and user.email:
            recipient_email = user.email
    elif request.guest_email and request.guest_email.strip():
        recipient_email = request.guest_email.strip()

    if not recipient_email:
        await RequestNotificationCRUD.record_skipped(
            request_id=request.id,
            event_type=event_type,
            idempotency_key=idempotency_key,
            reason=(
                "İletişim e-postası bulunamadı: misafir talepte e-posta "
                "adresi belirtilmediğinden bildirim gönderilmedi."
            ),
            db=db,
        )
        logger.info(
            "Request %s has no recipient email; notification skipped silently.",
            request.id,
        )
        return

    # Idempotency guard: if this exact notification has already succeeded, do nothing.
    existing = await RequestNotificationCRUD.get_by_idempotency_key(idempotency_key, db)
    if existing and existing.status == NotificationStatus.SENT:
        logger.info(
            "Notification %s was already sent; skipping duplicate.", idempotency_key
        )
        return

    notification = await RequestNotificationCRUD.create_or_get_pending(
        request_id=request.id,
        event_type=event_type,
        channel=NotificationChannel.EMAIL,
        recipient=recipient_email,
        subject=subject,
        body_snippet=body[:1000],
        idempotency_key=idempotency_key,
        db=db,
    )

    try:
        await EmailService.send_email(
            to_email=recipient_email,
            subject=subject,
            body=body,
        )
        await RequestNotificationCRUD.mark_sent(notification.id, db)
        logger.info(
            "Delivered %s notification for request %s to %s",
            event_type,
            request.id,
            recipient_email,
        )
    except Exception as exc:
        logger.error(
            "Failed delivering %s notification for request %s to %s: %s",
            event_type,
            request.id,
            recipient_email,
            exc,
        )
        await RequestNotificationCRUD.mark_failed(
            notification.id, error_message=str(exc), db=db
        )
        raise


@broker.task(**RETRYABLE)
async def notify_request_created_task(
    request_id: str,
    db: AsyncSession = TaskiqDepends(get_task_session),
) -> None:
    """Tell the citizen their request was received, with its tracking code.

    Idempotent: guarded by a unique idempotency_key in the notification table,
    so retrying on temporary transport failures will never duplicate delivery.
    """
    result = await db.execute(
        select(Request).where(Request.id == request_id, Request.deleted_at.is_(None))
    )
    request = result.scalars().first()
    if request is None:
        return

    subject, body = render_request_created_email(
        tracking_code=request.tracking_code,
        municipality_name=BELEDIYE_ADI,
    )
    idempotency_key = f"request:{request.id}:created"

    await _deliver_request_notification(
        request=request,
        event_type=NotificationEventType.REQUEST_CREATED,
        idempotency_key=idempotency_key,
        subject=subject,
        body=body,
        db=db,
    )


async def _apply_classification_result(
    request_id: str, category_id: str, db: AsyncSession, *, commit: bool = True
) -> Optional[str]:
    """Set Request.request_category_id (and, if the category has one,
    department_id too), journaling the department change the same way a
    human reassignment would (RequestCRUD.update_request) -- both
    changed_by_* columns left NULL, which
    RequestDepartmentAssignmentHistory's CHECK constraint allows: it only
    forbids naming *both* a staff member and an administrator, not naming
    neither, which is exactly "the system did this, not a person".

    Returns the department_id actually applied (None if the category has
    none configured), so classify_request_task can enqueue the citizen's
    department-assigned notification after this transaction commits, the
    same event a manual PATCH /request/{id} reassignment already sends
    (see RequestController.update_request) -- this auto-assignment path
    used to leave the citizen with no notification of it at all.

    `commit=False` lets classify_request_task fold this into the same
    transaction as the attempt rows it just recorded, so a failure here
    rolls back the attempts too instead of leaving them committed with no
    category ever applied (see that task's docstring).
    """
    result = await db.execute(
        select(RequestCategory).where(
            RequestCategory.id == category_id, RequestCategory.deleted_at.is_(None)
        )
    )
    category = result.scalars().first()
    values = {"request_category_id": category_id}
    if category is not None and category.default_department_id is not None:
        values["department_id"] = category.default_department_id
    elif category is not None:
        logger.warning(
            "Category %s has no default_department_id; request %s classified "
            "but left without a department (seed data may be incomplete).",
            category_id,
            request_id,
        )

    await db.execute(
        update(Request)
        .where(Request.id == request_id, Request.deleted_at.is_(None))
        .values(**values)
    )
    if "department_id" in values:
        await db.execute(
            insert(RequestDepartmentAssignmentHistory).values(
                request_id=request_id, department_id=values["department_id"]
            )
        )
    if commit:
        await db.commit()
    return values.get("department_id")


async def _apply_suspicious_result(
    request_id: str, db: AsyncSession, *, commit: bool = True
) -> None:
    """Set Request.is_suspicious = True. Unlike _apply_spam_result, this
    never replaces the category/department/priority steps -- is_suspicious
    never short-circuits HybridClassificationService.classify() (see its
    module docstring), so classify_request_task calls this *alongside* the
    ordinary category-found branch, not instead of it.

    `commit=False` for the same reason as the other _apply_*_result
    functions: so classify_request_task can fold this into the same
    transaction as the attempt rows and whatever else it applies.
    """
    await db.execute(
        update(Request)
        .where(Request.id == request_id, Request.deleted_at.is_(None))
        .values(is_suspicious=True)
    )
    if commit:
        await db.commit()


async def _apply_spam_result(
    request_id: str, db: AsyncSession, *, commit: bool = True
) -> None:
    """Set Request.is_spam = True. No category/department assignment ever
    happens for a spam verdict -- classify_request_task calls this instead
    of _apply_classification_result, never both, since
    HybridClassificationService.classify() never runs the category steps
    once spam short-circuits the chain (see its module docstring).

    `commit=False` for the same reason as _apply_classification_result: so
    classify_request_task can fold this into the same transaction as the
    attempt row(s) it just recorded.
    """
    await db.execute(
        update(Request)
        .where(Request.id == request_id, Request.deleted_at.is_(None))
        .values(is_spam=True)
    )
    if commit:
        await db.commit()


async def _apply_priority_result(
    request_id: str,
    priority_result: PriorityResult,
    db: AsyncSession,
    *,
    commit: bool = True,
) -> None:
    """Set Request.priority_score from a PriorityResult. The score formula
    itself (final_priority * scale) lives only on PriorityResult -- see
    src/services/priority_scoring.py -- so it is derived here, not
    duplicated as a second copy of the same constant.

    `commit=False` for the same reason as _apply_classification_result and
    _apply_spam_result: classify_request_task folds this into the same
    transaction as the classification attempts, the RequestPriorityHistory
    row, and the category it applies, so a failure anywhere rolls all of
    it back together rather than leaving a category applied with no
    priority ever scored, or vice versa.
    """
    await db.execute(
        update(Request)
        .where(Request.id == request_id, Request.deleted_at.is_(None))
        .values(priority_score=priority_result.priority_score)
    )
    if commit:
        await db.commit()


@broker.task(**RETRYABLE)
async def classify_request_task(
    request_id: str,
    db: AsyncSession = TaskiqDepends(get_task_session),
) -> None:
    """Run the hybrid spam -> TF-IDF -> LLM classification chain (see
    HybridClassificationService) for a newly created request, recording
    every attempt in RequestClassificationHistory and then either marking
    the request spam or, if a category step found one, applying it -- never
    both, since HybridClassificationService.classify() never runs the
    category steps once spam short-circuits the chain. When a category *is*
    applied, priority scoring (src/services/priority_scoring.py) runs right
    after it, recorded in its own RequestPriorityHistory -- never for spam,
    never when no category was found (there is no RequestCategory.
    default_priority to score against either case), and not at all when the
    found category has no default_priority configured (see the commit that
    added that column: a category with none is not an error, just
    unconfigured, and this step simply has nothing to compute from).

    is_suspicious (issue #20 PR 6) is orthogonal to all of the above: unlike
    is_spam it never short-circuits, so it is applied (_apply_suspicious_result)
    alongside whatever the category chain does -- a found category, an
    abstain, priority scoring, all still run exactly as they would if the
    request had not been flagged. Never applied for a spam verdict (see
    ClassificationResult's own docstring: is_suspicious is always False
    there).

    An automatic department assignment (found category has a
    default_department_id) enqueues notify_request_department_assigned_task
    the same way a manual PATCH /request/{id} reassignment already does
    (RequestController.update_request) -- only after this task's own
    transaction commits, fire-and-forget (logged, not raised, on a queueing
    failure), so the citizen is told about a routing decision no matter
    which path made it.

    Idempotent, checked *before* any classifier runs: a request already
    classified (a RequestClassificationHistoryCRUD row from SPAM_TFIDF,
    TFIDF or LLM already exists) is skipped outright. This matters more
    than the usual idempotency guard -- without it, a retry (RETRYABLE)
    would not just duplicate audit rows, it would call the LLM a second
    time and bill for it again. Priority scoring gets no separate guard of
    its own: it only ever runs nested inside the same already-guarded
    attempt, in the same SAVEPOINT as the classification attempts and the
    category/spam apply step, so it is covered by that single check the
    same way the category apply step already was -- a second, dedicated
    idempotency table for it would just be duplicating a guarantee this
    structure already gives for free. This is also why the attempt rows,
    the spam/category-department update, and the priority result are one
    transaction, committed together at the end: if committing the attempts
    individually succeeded but applying the rest then failed, a retry would
    see the pipeline as "already attempted" and skip it forever, permanently
    stranding a spam verdict, found category, or priority score that was
    never applied. Committing only once means a failure anywhere in the try
    block leaves no trace at all, so the idempotency guard lets the whole
    attempt run again from scratch.

    A request is never lost over a classification failure: every classifier
    already turns its own ordinary failure modes into a clean abstain
    without raising (see their abstain contracts), so anything that reaches
    the except block below is an infrastructure-level problem -- a DB
    error, the training CSV being unreadable, an unexpected bug -- not a
    classifier's opinion.

    The classifiers (and priority scoring's own urgency model) run with no
    transaction open: the category map is loaded and the read transaction
    committed first, so a slow TF-IDF fit or Anthropic call never holds a
    pooled connection while it waits. Only the writes open one again. The
    attempts and the apply steps run inside a SAVEPOINT (db.begin_nested()):
    on failure it is rolled back to automatically, which both discards only
    that work (not anything else already flushed/committed on this session)
    and leaves the session itself in a clean, usable state -- a DB-level
    error would otherwise abort the whole transaction, which would make the
    SYSTEM insert below fail too. The failure is then recorded as a SYSTEM
    row with the error message and re-raised so RETRYABLE gets a chance to
    recover a transient one. The request itself is left completely
    untouched either way, open for an operator to classify (or a spam
    verdict to be reviewed) by hand.
    """
    result = await db.execute(
        select(Request).where(Request.id == request_id, Request.deleted_at.is_(None))
    )
    request = result.scalars().first()
    if request is None:
        return

    if await RequestClassificationHistoryCRUD.has_pipeline_attempt(request_id, db):
        logger.info("Request %s already classified; skipping.", request_id)
        return

    description = request.description
    category_ids = await HybridClassificationService.load_category_ids(db)
    default_priorities = await HybridClassificationService.load_default_priorities(db)
    # End the read transaction before the classifiers run -- see the docstring.
    await db.commit()

    try:
        classification = await HybridClassificationService.classify(
            description, category_ids
        )

        # Priority scoring's own model call happens here, alongside
        # classify()'s, not inside the SAVEPOINT below -- same reason: no
        # slow or threaded call should hold a transaction open while it
        # runs (see the docstring). The baseline comes from the map loaded
        # before the commit above, not a query here: a query would reopen a
        # transaction and hold it through the urgency model call.
        # asyncio.to_thread hands the prediction to a worker thread exactly
        # like HybridClassificationService already does for its classifiers.
        priority_result: Optional[PriorityResult] = None
        if not classification.is_spam and classification.final_category_id is not None:
            base_priority = default_priorities.get(classification.final_category_id)
            if base_priority is not None:
                priority_result = await asyncio.to_thread(
                    score_priority, description, base_priority
                )

        assigned_department_id: Optional[str] = None
        async with db.begin_nested():
            for attempt in classification.attempts:
                await RequestClassificationHistoryCRUD.record(
                    request_id=request_id,
                    classifier_name=attempt.classifier_name,
                    db=db,
                    predicted_category_id=attempt.category_id,
                    confidence=attempt.confidence,
                    second_predicted_category_id=attempt.second_category_id,
                    second_confidence=attempt.second_confidence,
                    commit=False,
                )

            if classification.is_spam:
                await _apply_spam_result(request_id, db, commit=False)
            else:
                if classification.is_suspicious:
                    await _apply_suspicious_result(request_id, db, commit=False)
                if classification.final_category_id is not None:
                    assigned_department_id = await _apply_classification_result(
                        request_id, classification.final_category_id, db, commit=False
                    )
                    if priority_result is not None:
                        await RequestPriorityHistoryCRUD.record(
                            request_id=request_id,
                            base_priority=priority_result.base_priority,
                            final_priority=priority_result.final_priority,
                            db=db,
                            predicted_urgency=priority_result.predicted_urgency,
                            confidence=priority_result.confidence,
                            commit=False,
                        )
                        await _apply_priority_result(
                            request_id, priority_result, db, commit=False
                        )
        await db.commit()

        if assigned_department_id is not None:
            # Same event a manual PATCH /request/{id} reassignment already
            # sends (RequestController.update_request) -- enqueued only
            # after the transaction above commits, mirroring how the
            # controller only enqueues notify_request_created_task once
            # create_request's own row is committed. Fire-and-forget, same
            # try/except-and-log pattern as every other enqueue site: a
            # queueing failure must not undo (or fail) a classification
            # that already succeeded and committed.
            try:
                await notify_request_department_assigned_task.kiq(
                    request_id, assigned_department_id
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Failed to enqueue notify_request_department_assigned_task "
                    "for request %s: %s",
                    request_id,
                    exc,
                )
    except Exception as exc:
        logger.error("Classification failed for request %s: %s", request_id, exc)
        await RequestClassificationHistoryCRUD.record(
            request_id=request_id,
            classifier_name=ClassifierName.SYSTEM,
            db=db,
            error_message=str(exc)[:1000],
        )
        raise


@broker.task(**RETRYABLE)
async def notify_request_department_assigned_task(
    request_id: str,
    department_id: str,
    db: AsyncSession = TaskiqDepends(get_task_session),
) -> None:
    """Notify the citizen when their request is routed to a municipal unit."""
    result = await db.execute(
        select(Request).where(Request.id == request_id, Request.deleted_at.is_(None))
    )
    request = result.scalars().first()
    if request is None:
        return

    dept = await db.get(Department, department_id)
    dept_name = dept.name if dept else "İlgili Birim"

    subject, body = render_department_assigned_email(
        tracking_code=request.tracking_code,
        department_name=dept_name,
        municipality_name=BELEDIYE_ADI,
    )
    idempotency_key = f"request:{request.id}:department:{department_id}"

    await _deliver_request_notification(
        request=request,
        event_type=NotificationEventType.DEPARTMENT_ASSIGNED,
        idempotency_key=idempotency_key,
        subject=subject,
        body=body,
        db=db,
    )


@broker.task(**RETRYABLE)
async def notify_request_status_changed_task(
    request_id: str,
    event_type: str,
    resolution_description: Optional[str] = None,
    db: AsyncSession = TaskiqDepends(get_task_session),
) -> None:
    """Notify the citizen when their request reaches a terminal milestone (resolved / rejected)."""
    result = await db.execute(
        select(Request).where(Request.id == request_id, Request.deleted_at.is_(None))
    )
    request = result.scalars().first()
    if request is None:
        return

    typed_event = NotificationEventType(event_type)
    is_resolved = typed_event == NotificationEventType.STATUS_RESOLVED
    subject, body = render_resolution_status_email(
        tracking_code=request.tracking_code,
        is_resolved=is_resolved,
        resolution_description=resolution_description,
        municipality_name=BELEDIYE_ADI,
    )
    idempotency_key = f"request:{request.id}:{event_type.lower()}"

    await _deliver_request_notification(
        request=request,
        event_type=typed_event,
        idempotency_key=idempotency_key,
        subject=subject,
        body=body,
        db=db,
    )


@broker_schedule.task(
    schedule=[
        # Every morning at 08:00, before the day shift starts
        {"cron": "0 8 * * *"},
    ],
    **RETRYABLE,
)
async def cron_open_request_summary(
    db: AsyncSession = TaskiqDepends(get_task_session),
) -> None:
    """Log how many requests are still open, grouped by department.

    Read-only, so it is safe to run twice — hence RETRYABLE.
    """
    result = await db.execute(
        select(Request.department_id, func.count())
        .where(
            Request.deleted_at.is_(None),
            Request.resolution_status == ResolutionStatus.ONGOING,
        )
        .group_by(Request.department_id)
    )
    for department_id, count in result.all():
        print(f"[summary] department={department_id or '(atanmamış)'} open={count}")


@broker.task(**RETRYABLE)
async def notify_sla_alert_task(
    request_id: str,
    event_type: str,
    recipient_email: str,
    subject: str,
    body: str,
    idempotency_key: str,
    db: AsyncSession = TaskiqDepends(get_task_session),
) -> None:
    """Deliver an SLA warning or breach alert email with idempotency guarding."""
    typed_event = NotificationEventType(event_type)

    existing = await RequestNotificationCRUD.get_by_idempotency_key(idempotency_key, db)
    if existing and existing.status == NotificationStatus.SENT:
        logger.info(
            "SLA alert %s already sent to %s; skipping duplicate.",
            idempotency_key,
            recipient_email,
        )
        return

    notification = await RequestNotificationCRUD.create_or_get_pending(
        request_id=request_id,
        event_type=typed_event,
        channel=NotificationChannel.EMAIL,
        recipient=recipient_email,
        subject=subject,
        body_snippet=body[:1000],
        idempotency_key=idempotency_key,
        db=db,
    )

    try:
        await EmailService.send_email(
            to_email=recipient_email,
            subject=subject,
            body=body,
        )
        await RequestNotificationCRUD.mark_sent(notification.id, db)
        logger.info(
            "Delivered %s SLA alert for request %s to %s",
            event_type,
            request_id,
            recipient_email,
        )
    except Exception as exc:
        logger.error(
            "Failed delivering %s SLA alert for request %s to %s: %s",
            event_type,
            request_id,
            recipient_email,
            exc,
        )
        await RequestNotificationCRUD.mark_failed(
            notification.id, error_message=str(exc), db=db
        )
        raise


def _match_policy_in_memory(
    department_id: Optional[str],
    request_category_id: Optional[str],
    policies: List[SlaPolicy],
) -> Optional[SlaPolicy]:
    """Find the best-matching active SLA policy from a preloaded list.

    Hierarchy:
    1. department_id AND request_category_id
    2. request_category_id only
    3. department_id only
    4. global fallback (both None)
    """
    if department_id and request_category_id:
        for p in policies:
            if (
                p.department_id == department_id
                and p.request_category_id == request_category_id
            ):
                return p

    if request_category_id:
        for p in policies:
            if p.request_category_id == request_category_id and p.department_id is None:
                return p

    if department_id:
        for p in policies:
            if p.department_id == department_id and p.request_category_id is None:
                return p

    for p in policies:
        if p.department_id is None and p.request_category_id is None:
            return p

    return None


@broker_schedule.task(
    schedule=[
        # Every morning at 08:30, after shift start
        {"cron": "30 8 * * *"},
    ],
    **RETRYABLE,
)
async def cron_check_sla_violations(
    *,
    dispatch_async: bool = True,
    as_of: Optional[datetime] = None,
    db: AsyncSession = TaskiqDepends(get_task_session),
) -> int:
    """Scan all open ongoing requests, evaluate their SLA status,
    and dispatch graduated alerts:
    - APPROACHING: warn department staff (or admin if unassigned)
    - BREACHED: alert BOTH department staff AND municipality administrators

    Guarded by unique idempotency keys in RequestNotification.
    Returns the count of alerts queued/sent.
    """
    pol_stmt = select(SlaPolicy).where(
        SlaPolicy.deleted_at.is_(None),
        SlaPolicy.is_active.is_(True),
    )
    policies: List[SlaPolicy] = list((await db.execute(pol_stmt)).scalars().all())
    if not policies:
        logger.info("No active SLA policies configured; skipping SLA cron scan.")
        return 0

    req_stmt = select(Request).where(
        Request.deleted_at.is_(None),
        Request.resolution_status == ResolutionStatus.ONGOING,
    )
    requests: List[Request] = list((await db.execute(req_stmt)).scalars().all())
    if not requests:
        logger.info("No ongoing requests found for SLA evaluation.")
        return 0

    dept_stmt = select(Department).where(
        Department.deleted_at.is_(None),
        Department.is_active.is_(True),
    )
    dept_map: Dict[str, str] = {
        d.id: d.name for d in (await db.execute(dept_stmt)).scalars().all()
    }

    staff_stmt = select(DepartmentStaff).where(
        DepartmentStaff.deleted_at.is_(None),
        DepartmentStaff.is_active.is_(True),
    )
    staff_by_dept: Dict[str, List[DepartmentStaff]] = {}
    for s in (await db.execute(staff_stmt)).scalars().all():
        staff_by_dept.setdefault(s.department_id, []).append(s)

    admin_stmt = select(Administrator).where(
        Administrator.deleted_at.is_(None),
        Administrator.is_active.is_(True),
    )
    admins: List[Administrator] = list((await db.execute(admin_stmt)).scalars().all())

    alerts_count = 0

    for req in requests:
        matched_policy = _match_policy_in_memory(
            req.department_id, req.request_category_id, policies
        )
        sla = SlaService.calculate_sla(req, matched_policy, as_of=as_of)
        if sla is None or sla.status in (
            SlaStatus.NO_POLICY,
            SlaStatus.COMPLIANT,
            SlaStatus.RESOLVED_WITHIN_TARGET,
            SlaStatus.RESOLVED_AFTER_BREACH,
        ):
            continue

        dept_name = dept_map.get(req.department_id or "", "Atanmamış / Genel")

        # --- Kademe 1: Yaklaşma Uyarısı (APPROACHING) -> Birim Personeli ---
        if sla.status == SlaStatus.APPROACHING:
            staff_list = staff_by_dept.get(req.department_id or "", [])
            recipients = staff_list if staff_list else admins

            for person in recipients:
                idempotency_key = f"sla:warning:{req.id}:{person.email}"
                existing = await RequestNotificationCRUD.get_by_idempotency_key(
                    idempotency_key, db
                )
                if existing and existing.status == NotificationStatus.SENT:
                    continue

                subject, body = render_sla_warning_email(
                    tracking_code=req.tracking_code,
                    department_name=dept_name,
                    target_hours=sla.target_hours or 0,
                    municipality_name=BELEDIYE_ADI,
                    remaining_seconds=sla.remaining_seconds,
                )

                if dispatch_async:
                    await notify_sla_alert_task.kiq(
                        request_id=req.id,
                        event_type=NotificationEventType.SLA_WARNING.value,
                        recipient_email=person.email,
                        subject=subject,
                        body=body,
                        idempotency_key=idempotency_key,
                    )
                else:
                    await notify_sla_alert_task(
                        request_id=req.id,
                        event_type=NotificationEventType.SLA_WARNING.value,
                        recipient_email=person.email,
                        subject=subject,
                        body=body,
                        idempotency_key=idempotency_key,
                        db=db,
                    )
                alerts_count += 1

        # --- Kademe 2: Hedef Aşıldı (BREACHED) -> Hem Birim Personeli Hem Yönetici ---
        elif sla.status == SlaStatus.BREACHED:
            # 2a. Birim Personeline Bildirim
            staff_list = staff_by_dept.get(req.department_id or "", [])
            for staff_member in staff_list:
                idempotency_key = f"sla:breach:staff:{req.id}:{staff_member.email}"
                existing = await RequestNotificationCRUD.get_by_idempotency_key(
                    idempotency_key, db
                )
                if existing and existing.status == NotificationStatus.SENT:
                    continue

                subject, body = render_sla_breach_email(
                    tracking_code=req.tracking_code,
                    department_name=dept_name,
                    target_hours=sla.target_hours or 0,
                    municipality_name=BELEDIYE_ADI,
                    breached_by_seconds=sla.breached_by_seconds,
                    is_admin=False,
                )

                if dispatch_async:
                    await notify_sla_alert_task.kiq(
                        request_id=req.id,
                        event_type=NotificationEventType.SLA_BREACH_STAFF.value,
                        recipient_email=staff_member.email,
                        subject=subject,
                        body=body,
                        idempotency_key=idempotency_key,
                    )
                else:
                    await notify_sla_alert_task(
                        request_id=req.id,
                        event_type=NotificationEventType.SLA_BREACH_STAFF.value,
                        recipient_email=staff_member.email,
                        subject=subject,
                        body=body,
                        idempotency_key=idempotency_key,
                        db=db,
                    )
                alerts_count += 1

            # 2b. Yönetici / Amirlere Bildirim
            for admin_member in admins:
                idempotency_key = f"sla:breach:admin:{req.id}:{admin_member.email}"
                existing = await RequestNotificationCRUD.get_by_idempotency_key(
                    idempotency_key, db
                )
                if existing and existing.status == NotificationStatus.SENT:
                    continue

                subject, body = render_sla_breach_email(
                    tracking_code=req.tracking_code,
                    department_name=dept_name,
                    target_hours=sla.target_hours or 0,
                    municipality_name=BELEDIYE_ADI,
                    breached_by_seconds=sla.breached_by_seconds,
                    is_admin=True,
                )

                if dispatch_async:
                    await notify_sla_alert_task.kiq(
                        request_id=req.id,
                        event_type=NotificationEventType.SLA_BREACH_ADMIN.value,
                        recipient_email=admin_member.email,
                        subject=subject,
                        body=body,
                        idempotency_key=idempotency_key,
                    )
                else:
                    await notify_sla_alert_task(
                        request_id=req.id,
                        event_type=NotificationEventType.SLA_BREACH_ADMIN.value,
                        recipient_email=admin_member.email,
                        subject=subject,
                        body=body,
                        idempotency_key=idempotency_key,
                        db=db,
                    )
                alerts_count += 1

    logger.info(
        "cron_check_sla_violations completed: %d alerts dispatched.", alerts_count
    )
    return alerts_count
