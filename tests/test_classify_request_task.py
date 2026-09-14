"""Tests for classify_request_task (src/tasks/categories/request.py).

HybridClassificationService.classify() is mocked throughout -- its own
TF-IDF-then-LLM logic is covered by test_hybrid_classification.py; these
tests are about the task's own responsibilities: idempotency (never
re-running -- and re-billing -- the pipeline), applying a found category
(and its department) to the request, recording every attempt, and never
losing the request over a classification failure.
"""

import logging
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import select

import src.tasks.categories.request as request_task_module
from src.constants.classifier_name import ClassifierName
from src.crud.request_classification_history import RequestClassificationHistoryCRUD
from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.request import Request
from src.models.categories.sqlmodels.request_category import RequestCategory
from src.models.categories.sqlmodels.request_department_assignment_history import (
    RequestDepartmentAssignmentHistory,
)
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
    final_category_id, final_classifier_name=None, attempts=None, is_spam=False
) -> ClassificationResult:
    return ClassificationResult(
        attempts=attempts or [],
        final_classifier_name=final_classifier_name,
        final_category_id=final_category_id,
        is_spam=is_spam,
    )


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
