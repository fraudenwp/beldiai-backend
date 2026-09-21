"""Tests for classify_request_task (src/tasks/categories/request.py).

HybridClassificationService.classify() is mocked throughout -- its own
TF-IDF-then-LLM logic is covered by test_hybrid_classification.py; these
tests are about the task's own responsibilities: idempotency (never
re-running -- and re-billing -- the pipeline), applying a found category
(and its department) to the request, recording every attempt, never
losing the request over a classification failure, and (once a category is
found) scoring and recording a priority -- the urgency classifier is
likewise faked out here, its own blending logic is covered by
test_priority_scoring.py.
"""

import logging
from typing import Optional, Tuple
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import select

import src.tasks.categories.request as request_task_module
from src.constants.classifier_name import ClassifierName
from src.crud.request_classification_history import RequestClassificationHistoryCRUD
from src.crud.request_priority_history import RequestPriorityHistoryCRUD
from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.request import Request
from src.models.categories.sqlmodels.request_category import RequestCategory
from src.models.categories.sqlmodels.request_department_assignment_history import (
    RequestDepartmentAssignmentHistory,
)
from src.services import priority_scoring
from src.services.hybrid_classification import (
    ClassificationAttempt,
    ClassificationResult,
    HybridClassificationService,
)
from src.tasks.categories.request import classify_request_task


@pytest_asyncio.fixture
async def department(db_session: AsyncSession) -> Department:
    dept = Department(name="Fen İşleri Dairesi Başkanlığı", is_active=True)
    db_session.add(dept)
    await db_session.flush()
    return dept


@pytest_asyncio.fixture
async def category(db_session: AsyncSession, department: Department) -> RequestCategory:
    cat = RequestCategory(name="Altyapı", default_department_id=department.id)
    db_session.add(cat)
    await db_session.flush()
    return cat


@pytest_asyncio.fixture
async def category_with_priority(
    db_session: AsyncSession, department: Department
) -> RequestCategory:
    """A category with default_priority set -- distinct from `category`
    above (which deliberately has none, per RequestCategory's own nullable
    default_priority: a category with none configured is not an error, see
    that column's docstring), so priority-specific tests exercise the step
    actually running, and every other test above keeps exercising it
    *not* running without needing to fake the urgency classifier at all.
    """
    cat = RequestCategory(
        name="Su ve Kanalizasyon",
        default_department_id=department.id,
        default_priority=4,
    )
    db_session.add(cat)
    await db_session.flush()
    return cat


class _FakeUrgencyClassifier:
    def __init__(self, label: Optional[str], confidence: float) -> None:
        self._label = label
        self._confidence = confidence

    def predict_with_confidence(self, text: str) -> Tuple[Optional[str], float]:
        return self._label, self._confidence


def _install_fake_urgency(monkeypatch, label: Optional[str], confidence: float):
    fake = _FakeUrgencyClassifier(label, confidence)
    monkeypatch.setattr(priority_scoring, "_get_urgency_classifier", lambda: fake)
    return fake


@pytest_asyncio.fixture
async def request_row(db_session: AsyncSession) -> Request:
    req = Request(
        guest_name="Test Guest",
        guest_email="guest@example.com",
        description="Yolda büyük bir çukur var.",
        tracking_code="TRK-CLS-0001",
    )
    db_session.add(req)
    await db_session.flush()
    return req


def _result(
    final_category_id,
    final_classifier_name=None,
    attempts=None,
    is_spam=False,
    is_suspicious=False,
) -> ClassificationResult:
    return ClassificationResult(
        attempts=attempts or [],
        final_classifier_name=final_classifier_name,
        final_category_id=final_category_id,
        is_spam=is_spam,
        is_suspicious=is_suspicious,
    )


@pytest_asyncio.fixture(autouse=True)
async def _mock_department_assigned_notification(monkeypatch):
    """classify_request_task now enqueues notify_request_department_assigned_task
    after an automatic department assignment (see the task's own docstring)
    -- default every test below to a no-op mock of that .kiq() enqueue so
    tests that don't care about it (nearly all of them) never depend on a
    real broker/Redis connection being reachable. The dedicated tests below
    that do care read this same mock rather than installing a second one.
    """
    mock = AsyncMock()
    monkeypatch.setattr(
        request_task_module.notify_request_department_assigned_task, "kiq", mock
    )
    return mock


@pytest.mark.asyncio
async def test_missing_request_returns_silently(db_session: AsyncSession):
    await classify_request_task("nonexistent-id", db=db_session)  # must not raise


@pytest.mark.asyncio
async def test_applies_final_category_and_department(
    db_session: AsyncSession,
    request_row: Request,
    category: RequestCategory,
    department: Department,
    monkeypatch,
):
    attempt = ClassificationAttempt(
        classifier_name=ClassifierName.TFIDF,
        category_id=category.id,
        confidence=0.9,
    )
    mock_classify = AsyncMock(
        return_value=_result(category.id, ClassifierName.TFIDF, [attempt])
    )
    monkeypatch.setattr(HybridClassificationService, "classify", mock_classify)

    await classify_request_task(request_row.id, db=db_session)

    await db_session.refresh(request_row)
    assert request_row.request_category_id == category.id
    assert request_row.department_id == department.id

    history = await RequestClassificationHistoryCRUD.read_all_by_request_id(
        request_row.id, db_session
    )
    assert len(history) == 1
    assert history[0].classifier_name == ClassifierName.TFIDF
    assert history[0].predicted_category_id == category.id
    assert history[0].confidence == 0.9

    assignment = (
        (
            await db_session.execute(
                select(RequestDepartmentAssignmentHistory).where(
                    RequestDepartmentAssignmentHistory.request_id == request_row.id
                )
            )
        )
        .scalars()
        .one()
    )
    assert assignment.department_id == department.id
    assert assignment.changed_by_staff_id is None
    assert assignment.changed_by_administrator_id is None


@pytest.mark.asyncio
async def test_automatic_department_assignment_enqueues_notification(
    db_session: AsyncSession,
    request_row: Request,
    category: RequestCategory,
    department: Department,
    monkeypatch,
    _mock_department_assigned_notification,
):
    attempt = ClassificationAttempt(
        classifier_name=ClassifierName.TFIDF, category_id=category.id, confidence=0.9
    )
    mock_classify = AsyncMock(
        return_value=_result(category.id, ClassifierName.TFIDF, [attempt])
    )
    monkeypatch.setattr(HybridClassificationService, "classify", mock_classify)

    await classify_request_task(request_row.id, db=db_session)

    _mock_department_assigned_notification.assert_awaited_once_with(
        request_row.id, department.id
    )


@pytest.mark.asyncio
async def test_no_department_found_enqueues_no_notification(
    db_session: AsyncSession,
    request_row: Request,
    monkeypatch,
    _mock_department_assigned_notification,
):
    category_without_department = RequestCategory(name="Diğer (bildirimsiz)")
    db_session.add(category_without_department)
    await db_session.flush()

    attempt = ClassificationAttempt(
        classifier_name=ClassifierName.TFIDF,
        category_id=category_without_department.id,
        confidence=0.9,
    )
    mock_classify = AsyncMock(
        return_value=_result(
            category_without_department.id, ClassifierName.TFIDF, [attempt]
        )
    )
    monkeypatch.setattr(HybridClassificationService, "classify", mock_classify)

    await classify_request_task(request_row.id, db=db_session)

    _mock_department_assigned_notification.assert_not_awaited()


@pytest.mark.asyncio
async def test_spam_marks_request_and_skips_category_assignment(
    db_session: AsyncSession,
    request_row: Request,
    monkeypatch,
):
    attempt = ClassificationAttempt(
        classifier_name=ClassifierName.SPAM_TFIDF,
        category_id=None,
        confidence=0.92,
    )
    mock_classify = AsyncMock(return_value=_result(None, None, [attempt], is_spam=True))
    monkeypatch.setattr(HybridClassificationService, "classify", mock_classify)

    await classify_request_task(request_row.id, db=db_session)

    await db_session.refresh(request_row)
    assert request_row.is_spam is True
    assert request_row.request_category_id is None
    assert request_row.department_id is None

    history = await RequestClassificationHistoryCRUD.read_all_by_request_id(
        request_row.id, db_session
    )
    assert len(history) == 1
    assert history[0].classifier_name == ClassifierName.SPAM_TFIDF
    assert history[0].predicted_category_id is None
    assert history[0].confidence == 0.92

    # No department assignment history row either -- spam is never routed.
    assignment = (
        (
            await db_session.execute(
                select(RequestDepartmentAssignmentHistory).where(
                    RequestDepartmentAssignmentHistory.request_id == request_row.id
                )
            )
        )
        .scalars()
        .first()
    )
    assert assignment is None


@pytest.mark.asyncio
async def test_spam_attempt_counts_for_idempotency_and_is_not_reprocessed(
    db_session: AsyncSession,
    request_row: Request,
    monkeypatch,
):
    attempt = ClassificationAttempt(
        classifier_name=ClassifierName.SPAM_TFIDF, category_id=None, confidence=0.92
    )
    mock_classify = AsyncMock(return_value=_result(None, None, [attempt], is_spam=True))
    monkeypatch.setattr(HybridClassificationService, "classify", mock_classify)

    await classify_request_task(request_row.id, db=db_session)
    assert mock_classify.await_count == 1

    # A retry (or duplicate enqueue) must not re-run the pipeline just
    # because the only row on file is a SPAM_TFIDF one, not TFIDF/LLM.
    await classify_request_task(request_row.id, db=db_session)
    assert mock_classify.await_count == 1

    history = await RequestClassificationHistoryCRUD.read_all_by_request_id(
        request_row.id, db_session
    )
    assert len(history) == 1

    await db_session.refresh(request_row)
    assert request_row.is_spam is True


@pytest.mark.asyncio
async def test_records_every_attempt_even_when_llm_also_abstains(
    db_session: AsyncSession,
    request_row: Request,
    category: RequestCategory,
    monkeypatch,
):
    attempts = [
        ClassificationAttempt(
            classifier_name=ClassifierName.TFIDF, category_id=None, confidence=0.2
        ),
        ClassificationAttempt(
            classifier_name=ClassifierName.LLM, category_id=None, confidence=0.5
        ),
    ]
    mock_classify = AsyncMock(return_value=_result(None, None, attempts))
    monkeypatch.setattr(HybridClassificationService, "classify", mock_classify)

    await classify_request_task(request_row.id, db=db_session)

    await db_session.refresh(request_row)
    assert request_row.request_category_id is None
    assert request_row.department_id is None

    history = await RequestClassificationHistoryCRUD.read_all_by_request_id(
        request_row.id, db_session
    )
    assert len(history) == 2
    assert [row.classifier_name for row in history] == [
        ClassifierName.TFIDF,
        ClassifierName.LLM,
    ]


@pytest.mark.asyncio
async def test_idempotent_does_not_run_the_pipeline_twice(
    db_session: AsyncSession,
    request_row: Request,
    category: RequestCategory,
    monkeypatch,
):
    attempt = ClassificationAttempt(
        classifier_name=ClassifierName.TFIDF, category_id=category.id, confidence=0.9
    )
    mock_classify = AsyncMock(
        return_value=_result(category.id, ClassifierName.TFIDF, [attempt])
    )
    monkeypatch.setattr(HybridClassificationService, "classify", mock_classify)

    await classify_request_task(request_row.id, db=db_session)
    assert mock_classify.await_count == 1

    # Second run (e.g. a Taskiq retry, or a duplicate enqueue) must not
    # touch HybridClassificationService.classify again -- doing so would
    # bill the LLM step a second time for the same request.
    await classify_request_task(request_row.id, db=db_session)
    assert mock_classify.await_count == 1

    history = await RequestClassificationHistoryCRUD.read_all_by_request_id(
        request_row.id, db_session
    )
    assert len(history) == 1


@pytest.mark.asyncio
async def test_failure_is_recorded_as_system_and_reraised(
    db_session: AsyncSession, request_row: Request, monkeypatch
):
    mock_classify = AsyncMock(side_effect=RuntimeError("classifier pipeline exploded"))
    monkeypatch.setattr(HybridClassificationService, "classify", mock_classify)

    with pytest.raises(RuntimeError, match="classifier pipeline exploded"):
        await classify_request_task(request_row.id, db=db_session)

    await db_session.refresh(request_row)
    assert request_row.request_category_id is None

    history = await RequestClassificationHistoryCRUD.read_all_by_request_id(
        request_row.id, db_session
    )
    assert len(history) == 1
    assert history[0].classifier_name == ClassifierName.SYSTEM
    assert "classifier pipeline exploded" in history[0].error_message


@pytest.mark.asyncio
async def test_failure_does_not_count_as_a_pipeline_attempt_for_idempotency(
    db_session: AsyncSession,
    request_row: Request,
    category: RequestCategory,
    monkeypatch,
):
    # A SYSTEM failure row must not silently suppress a later, successful
    # retry -- has_pipeline_attempt only looks at TFIDF/LLM rows.
    failing_classify = AsyncMock(side_effect=RuntimeError("boom"))
    monkeypatch.setattr(HybridClassificationService, "classify", failing_classify)
    with pytest.raises(RuntimeError):
        await classify_request_task(request_row.id, db=db_session)

    attempt = ClassificationAttempt(
        classifier_name=ClassifierName.TFIDF, category_id=category.id, confidence=0.9
    )
    succeeding_classify = AsyncMock(
        return_value=_result(category.id, ClassifierName.TFIDF, [attempt])
    )
    monkeypatch.setattr(HybridClassificationService, "classify", succeeding_classify)
    await classify_request_task(request_row.id, db=db_session)

    await db_session.refresh(request_row)
    assert request_row.request_category_id == category.id


@pytest.mark.asyncio
async def test_missing_default_department_is_applied_silently_but_logged(
    db_session: AsyncSession, request_row: Request, monkeypatch, caplog
):
    """A category found by the pipeline but never seeded with a department
    (default_department_id NULL) must not crash the task, but it also must
    not vanish without a trace -- see _apply_classification_result.
    """
    category_without_department = RequestCategory(name="Diğer")
    db_session.add(category_without_department)
    await db_session.flush()

    attempt = ClassificationAttempt(
        classifier_name=ClassifierName.TFIDF,
        category_id=category_without_department.id,
        confidence=0.9,
    )
    mock_classify = AsyncMock(
        return_value=_result(
            category_without_department.id, ClassifierName.TFIDF, [attempt]
        )
    )
    monkeypatch.setattr(HybridClassificationService, "classify", mock_classify)

    with caplog.at_level(logging.WARNING):
        await classify_request_task(request_row.id, db=db_session)

    await db_session.refresh(request_row)
    assert request_row.request_category_id == category_without_department.id
    assert request_row.department_id is None
    assert any(
        "no default_department_id" in record.message for record in caplog.records
    )


@pytest.mark.asyncio
async def test_apply_failure_rolls_back_attempts_and_allows_full_retry(
    db_session: AsyncSession,
    request_row: Request,
    category: RequestCategory,
    department: Department,
    monkeypatch,
):
    """The attempt rows and the category/department update are one
    transaction (see classify_request_task's docstring): if applying the
    result fails after the attempt rows were inserted, everything must roll
    back together, not just get stuck with a committed TFIDF row that would
    make has_pipeline_attempt forever skip re-running the pipeline while
    the found category is never applied.
    """
    attempt = ClassificationAttempt(
        classifier_name=ClassifierName.TFIDF, category_id=category.id, confidence=0.9
    )
    mock_classify = AsyncMock(
        return_value=_result(category.id, ClassifierName.TFIDF, [attempt])
    )
    monkeypatch.setattr(HybridClassificationService, "classify", mock_classify)

    original_apply = request_task_module._apply_classification_result
    monkeypatch.setattr(
        request_task_module,
        "_apply_classification_result",
        AsyncMock(side_effect=RuntimeError("apply exploded")),
    )

    with pytest.raises(RuntimeError, match="apply exploded"):
        await classify_request_task(request_row.id, db=db_session)

    # Only the SYSTEM failure row should exist -- the TFIDF attempt must
    # not have survived, or the next line's retry would be skipped.
    history = await RequestClassificationHistoryCRUD.read_all_by_request_id(
        request_row.id, db_session
    )
    assert len(history) == 1
    assert history[0].classifier_name == ClassifierName.SYSTEM

    await db_session.refresh(request_row)
    assert request_row.request_category_id is None

    monkeypatch.setattr(
        request_task_module, "_apply_classification_result", original_apply
    )
    await classify_request_task(request_row.id, db=db_session)

    await db_session.refresh(request_row)
    assert request_row.request_category_id == category.id
    assert request_row.department_id == department.id

    history = await RequestClassificationHistoryCRUD.read_all_by_request_id(
        request_row.id, db_session
    )
    assert [row.classifier_name for row in history] == [
        ClassifierName.SYSTEM,
        ClassifierName.TFIDF,
    ]


@pytest.mark.asyncio
async def test_genuine_db_error_still_records_system_row(
    db_session: AsyncSession,
    request_row: Request,
    monkeypatch,
):
    """A real DB-level failure (not just a mocked Python exception) aborts
    the session's transaction in Postgres; the except block must roll back
    before it tries to insert the SYSTEM row, or that insert would itself
    fail on the poisoned transaction. Forced here via a foreign-key
    violation -- an attempt naming a predicted_category_id that doesn't
    exist -- which is a genuine IntegrityError raised by the DB, not a mock.
    """
    attempt = ClassificationAttempt(
        classifier_name=ClassifierName.TFIDF,
        category_id="00000000-0000-0000-0000-000000000000",
        confidence=0.9,
    )
    mock_classify = AsyncMock(return_value=_result(None, None, [attempt]))
    monkeypatch.setattr(HybridClassificationService, "classify", mock_classify)

    with pytest.raises(IntegrityError):
        await classify_request_task(request_row.id, db=db_session)

    history = await RequestClassificationHistoryCRUD.read_all_by_request_id(
        request_row.id, db_session
    )
    assert len(history) == 1
    assert history[0].classifier_name == ClassifierName.SYSTEM


@pytest.mark.asyncio
async def test_classifiers_run_without_an_open_db_transaction(
    db_session: AsyncSession,
    request_row: Request,
    category: RequestCategory,
    monkeypatch,
):
    # A slow TF-IDF fit or Anthropic call must not hold a pooled connection:
    # the task commits its read transaction before handing off, and passes
    # the category map in rather than the session.
    seen = {}

    async def _classify(text, category_ids):
        seen["in_transaction"] = db_session.in_transaction()
        seen["category_ids"] = dict(category_ids)
        return _result(None, None, [])

    monkeypatch.setattr(HybridClassificationService, "classify", _classify)

    await classify_request_task.original_func(request_row.id, db_session)

    assert seen["in_transaction"] is False
    assert seen["category_ids"] == {category.name: category.id}


@pytest.mark.asyncio
async def test_priority_scoring_runs_without_an_open_db_transaction(
    db_session: AsyncSession,
    request_row: Request,
    category_with_priority: RequestCategory,
    monkeypatch,
):
    # Same rule for the urgency model, whose first call in a worker is a
    # full fit. Expunged so the task cannot read the category from the
    # identity map -- a fresh worker session has nothing cached and would
    # have to query for it, opening a transaction.
    db_session.expunge(category_with_priority)
    attempt = ClassificationAttempt(
        classifier_name=ClassifierName.TFIDF,
        category_id=category_with_priority.id,
        confidence=0.9,
    )
    mock_classify = AsyncMock(
        return_value=_result(category_with_priority.id, ClassifierName.TFIDF, [attempt])
    )
    monkeypatch.setattr(HybridClassificationService, "classify", mock_classify)
    seen = {}

    def _score_priority(text, base_priority):
        seen["in_transaction"] = db_session.in_transaction()
        seen["base_priority"] = base_priority
        return priority_scoring.PriorityResult(
            base_priority=base_priority,
            predicted_urgency=None,
            confidence=0.3,
            final_priority=base_priority,
        )

    monkeypatch.setattr(request_task_module, "score_priority", _score_priority)

    await classify_request_task(request_row.id, db=db_session)

    assert seen["in_transaction"] is False
    assert seen["base_priority"] == 4


# ---------------------------------------------------------------------------
# Priority scoring: runs only after a category is found, only when that
# category has a default_priority configured -- see
# src/services/priority_scoring.py and this task's own docstring.
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_is_suspicious_applied_alongside_found_category(
    db_session: AsyncSession,
    request_row: Request,
    category: RequestCategory,
    department: Department,
    monkeypatch,
):
    attempt = ClassificationAttempt(
        classifier_name=ClassifierName.TFIDF, category_id=category.id, confidence=0.9
    )
    mock_classify = AsyncMock(
        return_value=_result(
            category.id, ClassifierName.TFIDF, [attempt], is_suspicious=True
        )
    )
    monkeypatch.setattr(HybridClassificationService, "classify", mock_classify)

    await classify_request_task(request_row.id, db=db_session)

    await db_session.refresh(request_row)
    assert request_row.is_suspicious is True
    assert request_row.is_spam is False
    # is_suspicious never blocks the ordinary category/department flow.
    assert request_row.request_category_id == category.id
    assert request_row.department_id == department.id


@pytest.mark.asyncio
async def test_is_suspicious_applied_when_no_category_found(
    db_session: AsyncSession, request_row: Request, monkeypatch
):
    attempts = [
        ClassificationAttempt(
            classifier_name=ClassifierName.TFIDF, category_id=None, confidence=0.2
        ),
        ClassificationAttempt(
            classifier_name=ClassifierName.LLM, category_id=None, confidence=0.5
        ),
    ]
    mock_classify = AsyncMock(
        return_value=_result(None, None, attempts, is_suspicious=True)
    )
    monkeypatch.setattr(HybridClassificationService, "classify", mock_classify)

    await classify_request_task(request_row.id, db=db_session)

    await db_session.refresh(request_row)
    assert request_row.is_suspicious is True
    assert request_row.request_category_id is None


@pytest.mark.asyncio
async def test_is_suspicious_stays_false_by_default(
    db_session: AsyncSession,
    request_row: Request,
    category: RequestCategory,
    monkeypatch,
):
    attempt = ClassificationAttempt(
        classifier_name=ClassifierName.TFIDF, category_id=category.id, confidence=0.9
    )
    mock_classify = AsyncMock(
        return_value=_result(category.id, ClassifierName.TFIDF, [attempt])
    )
    monkeypatch.setattr(HybridClassificationService, "classify", mock_classify)

    await classify_request_task(request_row.id, db=db_session)

    await db_session.refresh(request_row)
    assert request_row.is_suspicious is False


@pytest.mark.asyncio
async def test_priority_computed_and_recorded_when_category_found(
    db_session: AsyncSession,
    request_row: Request,
    category_with_priority: RequestCategory,
    monkeypatch,
):
    attempt = ClassificationAttempt(
        classifier_name=ClassifierName.TFIDF,
        category_id=category_with_priority.id,
        confidence=0.9,
    )
    mock_classify = AsyncMock(
        return_value=_result(category_with_priority.id, ClassifierName.TFIDF, [attempt])
    )
    monkeypatch.setattr(HybridClassificationService, "classify", mock_classify)
    _install_fake_urgency(monkeypatch, "5", 0.8)  # base=4, confident above -> clip to 5

    await classify_request_task(request_row.id, db=db_session)

    await db_session.refresh(request_row)
    assert request_row.priority_score == pytest.approx(100.0)  # final=5 * 20

    priority_history = await RequestPriorityHistoryCRUD.read_all_by_request_id(
        request_row.id, db_session
    )
    assert len(priority_history) == 1
    assert priority_history[0].base_priority == 4
    assert priority_history[0].predicted_urgency == 5
    assert priority_history[0].confidence == pytest.approx(0.8)
    assert priority_history[0].final_priority == 5


@pytest.mark.asyncio
async def test_priority_clips_a_confident_prediction_within_task_flow(
    db_session: AsyncSession,
    request_row: Request,
    category_with_priority: RequestCategory,
    monkeypatch,
):
    attempt = ClassificationAttempt(
        classifier_name=ClassifierName.TFIDF,
        category_id=category_with_priority.id,
        confidence=0.9,
    )
    mock_classify = AsyncMock(
        return_value=_result(category_with_priority.id, ClassifierName.TFIDF, [attempt])
    )
    monkeypatch.setattr(HybridClassificationService, "classify", mock_classify)
    # base=4, model confidently says "2" (two levels down) -- must clip to
    # base-1=3, not follow the raw prediction all the way to 2.
    _install_fake_urgency(monkeypatch, "2", 0.9)

    await classify_request_task(request_row.id, db=db_session)

    await db_session.refresh(request_row)
    assert request_row.priority_score == pytest.approx(60.0)  # final=3 * 20

    priority_history = await RequestPriorityHistoryCRUD.read_all_by_request_id(
        request_row.id, db_session
    )
    assert priority_history[0].predicted_urgency == 2
    assert priority_history[0].final_priority == 3


@pytest.mark.asyncio
async def test_priority_uses_base_directly_when_urgency_abstains(
    db_session: AsyncSession,
    request_row: Request,
    category_with_priority: RequestCategory,
    monkeypatch,
):
    attempt = ClassificationAttempt(
        classifier_name=ClassifierName.TFIDF,
        category_id=category_with_priority.id,
        confidence=0.9,
    )
    mock_classify = AsyncMock(
        return_value=_result(category_with_priority.id, ClassifierName.TFIDF, [attempt])
    )
    monkeypatch.setattr(HybridClassificationService, "classify", mock_classify)
    _install_fake_urgency(monkeypatch, None, 0.3)  # abstain

    await classify_request_task(request_row.id, db=db_session)

    await db_session.refresh(request_row)
    assert request_row.priority_score == pytest.approx(80.0)  # base=4 * 20, unchanged

    priority_history = await RequestPriorityHistoryCRUD.read_all_by_request_id(
        request_row.id, db_session
    )
    assert priority_history[0].predicted_urgency is None
    assert priority_history[0].final_priority == 4


@pytest.mark.asyncio
async def test_priority_not_computed_when_spam(
    db_session: AsyncSession, request_row: Request, monkeypatch
):
    attempt = ClassificationAttempt(
        classifier_name=ClassifierName.SPAM_TFIDF, category_id=None, confidence=0.92
    )
    mock_classify = AsyncMock(return_value=_result(None, None, [attempt], is_spam=True))
    monkeypatch.setattr(HybridClassificationService, "classify", mock_classify)
    # No _install_fake_urgency -- if the code wrongly tried to score
    # priority here anyway, it would hit the real singleton, and the
    # assertion below would still catch it via an unexpected history row.

    await classify_request_task(request_row.id, db=db_session)

    await db_session.refresh(request_row)
    assert request_row.priority_score == pytest.approx(50.0)  # untouched default

    priority_history = await RequestPriorityHistoryCRUD.read_all_by_request_id(
        request_row.id, db_session
    )
    assert priority_history == []


@pytest.mark.asyncio
async def test_priority_not_computed_when_no_category_found(
    db_session: AsyncSession, request_row: Request, monkeypatch
):
    attempts = [
        ClassificationAttempt(
            classifier_name=ClassifierName.TFIDF, category_id=None, confidence=0.2
        ),
        ClassificationAttempt(
            classifier_name=ClassifierName.LLM, category_id=None, confidence=0.5
        ),
    ]
    mock_classify = AsyncMock(return_value=_result(None, None, attempts))
    monkeypatch.setattr(HybridClassificationService, "classify", mock_classify)

    await classify_request_task(request_row.id, db=db_session)

    await db_session.refresh(request_row)
    assert request_row.priority_score == pytest.approx(50.0)

    priority_history = await RequestPriorityHistoryCRUD.read_all_by_request_id(
        request_row.id, db_session
    )
    assert priority_history == []


@pytest.mark.asyncio
async def test_priority_not_computed_when_category_has_no_default_priority(
    db_session: AsyncSession,
    request_row: Request,
    category: RequestCategory,  # deliberately the fixture with no default_priority
    monkeypatch,
):
    attempt = ClassificationAttempt(
        classifier_name=ClassifierName.TFIDF, category_id=category.id, confidence=0.9
    )
    mock_classify = AsyncMock(
        return_value=_result(category.id, ClassifierName.TFIDF, [attempt])
    )
    monkeypatch.setattr(HybridClassificationService, "classify", mock_classify)

    await classify_request_task(request_row.id, db=db_session)

    await db_session.refresh(request_row)
    assert request_row.priority_score == pytest.approx(50.0)
    assert request_row.request_category_id == category.id  # category still applied

    priority_history = await RequestPriorityHistoryCRUD.read_all_by_request_id(
        request_row.id, db_session
    )
    assert priority_history == []


@pytest.mark.asyncio
async def test_priority_apply_failure_rolls_back_everything_and_allows_full_retry(
    db_session: AsyncSession,
    request_row: Request,
    category_with_priority: RequestCategory,
    monkeypatch,
):
    """Mirrors test_apply_failure_rolls_back_attempts_and_allows_full_retry,
    but for the priority step: if it fails after the classification
    attempts and category were already written in the same SAVEPOINT,
    everything must roll back together, not leave a committed category
    with no priority ever scored (which would make has_pipeline_attempt
    skip the request forever on retry).

    Captures request_id as a plain string up front, and refreshes
    request_row before every later attribute read: unlike the
    category-only failure test this mirrors, `_apply_classification_result`
    here *succeeds* before the priority step fails -- its UPDATE expires
    request_row's cached attributes as an ORM-synchronization side effect
    (SQLAlchemy's bulk-update-then-nested-rollback behavior), even though
    the update itself is rolled back. Reading `request_row.id` after that
    without an explicit refresh triggers an implicit lazy-load this test
    harness cannot service outside an awaited call, not a bug in the task
    itself.
    """
    request_id = request_row.id
    attempt = ClassificationAttempt(
        classifier_name=ClassifierName.TFIDF,
        category_id=category_with_priority.id,
        confidence=0.9,
    )
    mock_classify = AsyncMock(
        return_value=_result(category_with_priority.id, ClassifierName.TFIDF, [attempt])
    )
    monkeypatch.setattr(HybridClassificationService, "classify", mock_classify)
    _install_fake_urgency(monkeypatch, "5", 0.8)

    original_apply_priority = request_task_module._apply_priority_result
    monkeypatch.setattr(
        request_task_module,
        "_apply_priority_result",
        AsyncMock(side_effect=RuntimeError("priority apply exploded")),
    )

    with pytest.raises(RuntimeError, match="priority apply exploded"):
        await classify_request_task(request_id, db=db_session)

    # Nothing survived: not the TFIDF attempt, not the category, not the
    # priority history row -- only the SYSTEM failure row.
    history = await RequestClassificationHistoryCRUD.read_all_by_request_id(
        request_id, db_session
    )
    assert [row.classifier_name for row in history] == [ClassifierName.SYSTEM]

    await db_session.refresh(request_row)
    assert request_row.request_category_id is None
    assert request_row.priority_score == pytest.approx(50.0)

    priority_history = await RequestPriorityHistoryCRUD.read_all_by_request_id(
        request_id, db_session
    )
    assert priority_history == []

    monkeypatch.setattr(
        request_task_module, "_apply_priority_result", original_apply_priority
    )
    await classify_request_task(request_id, db=db_session)

    await db_session.refresh(request_row)
    assert request_row.request_category_id == category_with_priority.id
    assert request_row.priority_score == pytest.approx(100.0)

    priority_history = await RequestPriorityHistoryCRUD.read_all_by_request_id(
        request_id, db_session
    )
    assert len(priority_history) == 1
