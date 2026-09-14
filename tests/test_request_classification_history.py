"""Tests for src/crud/request_classification_history.py, and for
RequestCRUD.update_request's operator-override tracking: a staff/admin
directly setting Request.request_category_id must itself be recorded as a
ClassifierName.OPERATOR row -- see the model docstring on
RequestClassificationHistory for why this isn't shaped like the
review/resolution/department history tables' single-actor CHECK
constraint.
"""

import pytest
import pytest_asyncio
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import select

from src.constants.classifier_name import ClassifierName
from src.constants.role import Role
from src.crud.request import RequestCRUD
from src.crud.request_classification_history import RequestClassificationHistoryCRUD
from src.models.categories.sqlmodels.administrator import Administrator
from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.department_staff import DepartmentStaff
from src.models.categories.sqlmodels.request import Request, RequestUpdate
from src.models.categories.sqlmodels.request_category import RequestCategory
from src.models.categories.sqlmodels.request_classification_history import (
    RequestClassificationHistory,
)
from src.utils.current_user import CurrentUser
from src.utils.password import hash_password


@pytest_asyncio.fixture
async def administrator(db_session: AsyncSession) -> Administrator:
    admin = Administrator(
        first_name="Test",
        last_name="Administrator",
        email="classification-admin@example.com",
        password_hash=hash_password("test-password-123"),
    )
    db_session.add(admin)
    await db_session.flush()
    return admin


@pytest_asyncio.fixture
async def department_staff(db_session: AsyncSession) -> DepartmentStaff:
    dept = Department(name="Classification History Test Department", is_active=True)
    db_session.add(dept)
    await db_session.flush()

    staff = DepartmentStaff(
        department_id=dept.id,
        first_name="Test",
        last_name="Staff",
        email="classification-staff@example.com",
        password_hash=hash_password("test-password-123"),
    )
    db_session.add(staff)
    await db_session.flush()
    return staff


@pytest_asyncio.fixture
async def category(db_session: AsyncSession) -> RequestCategory:
    cat = RequestCategory(name="Altyapı")
    db_session.add(cat)
    await db_session.flush()
    return cat


@pytest_asyncio.fixture
async def other_category(db_session: AsyncSession) -> RequestCategory:
    cat = RequestCategory(name="Temizlik")
    db_session.add(cat)
    await db_session.flush()
    return cat


@pytest_asyncio.fixture
async def request_row(db_session: AsyncSession) -> Request:
    req = Request(
        guest_name="Test Guest",
        guest_email="guest@example.com",
        description="Yol çukuru var.",
        tracking_code="TRK-HIST-0001",
    )
    db_session.add(req)
    await db_session.flush()
    return req


@pytest.mark.asyncio
async def test_record_and_read_all_by_request_id(
    db_session: AsyncSession, request_row: Request, category: RequestCategory
):
    await RequestClassificationHistoryCRUD.record(
        request_id=request_row.id,
        classifier_name=ClassifierName.TFIDF,
        db=db_session,
        confidence=0.3,
    )
    await RequestClassificationHistoryCRUD.record(
        request_id=request_row.id,
        classifier_name=ClassifierName.LLM,
        db=db_session,
        predicted_category_id=category.id,
        confidence=0.9,
    )

    history = await RequestClassificationHistoryCRUD.read_all_by_request_id(
        request_row.id, db_session
    )

    assert len(history) == 2
    assert [row.classifier_name for row in history] == [
        ClassifierName.TFIDF,
        ClassifierName.LLM,
    ]
    assert history[0].predicted_category_id is None
    assert history[1].predicted_category_id == category.id


@pytest.mark.asyncio
async def test_has_pipeline_attempt_false_before_any_row(
    db_session: AsyncSession, request_row: Request
):
    assert (
        await RequestClassificationHistoryCRUD.has_pipeline_attempt(
            request_row.id, db_session
        )
        is False
    )


@pytest.mark.asyncio
async def test_has_pipeline_attempt_true_after_tfidf_row(
    db_session: AsyncSession, request_row: Request
):
    await RequestClassificationHistoryCRUD.record(
        request_id=request_row.id,
        classifier_name=ClassifierName.TFIDF,
        db=db_session,
        confidence=0.2,
    )

    assert (
        await RequestClassificationHistoryCRUD.has_pipeline_attempt(
            request_row.id, db_session
        )
        is True
    )


@pytest.mark.asyncio
async def test_has_pipeline_attempt_ignores_operator_rows(
    db_session: AsyncSession,
    request_row: Request,
    category: RequestCategory,
    administrator: Administrator,
):
    # An operator override happening (before the pipeline ever ran, e.g. a
    # staff member classifying by hand right away) must not suppress the
    # pipeline's own attempt later.
    await RequestClassificationHistoryCRUD.record(
        request_id=request_row.id,
        classifier_name=ClassifierName.OPERATOR,
        db=db_session,
        predicted_category_id=category.id,
        overridden_by_administrator_id=administrator.id,
    )

    assert (
        await RequestClassificationHistoryCRUD.has_pipeline_attempt(
            request_row.id, db_session
        )
        is False
    )


@pytest.mark.asyncio
async def test_update_request_records_operator_override_when_category_changes(
    db_session: AsyncSession,
    request_row: Request,
    category: RequestCategory,
    administrator: Administrator,
):
    admin = CurrentUser(id=administrator.id, role=Role.ADMINISTRATOR)

    await RequestCRUD.update_request(
        request_row.id,
        RequestUpdate(request_category_id=category.id),
        db_session,
        admin,
        changed_by_administrator_id=admin.id,
    )

    result = await db_session.execute(
        select(RequestClassificationHistory).where(
            RequestClassificationHistory.request_id == request_row.id
        )
    )
    rows = result.scalars().all()
    assert len(rows) == 1
    assert rows[0].classifier_name == ClassifierName.OPERATOR
    assert rows[0].predicted_category_id == category.id
    assert rows[0].overridden_by_administrator_id == admin.id
    assert rows[0].overridden_by_staff_id is None


@pytest.mark.asyncio
async def test_update_request_does_not_record_when_category_unchanged(
    db_session: AsyncSession,
    request_row: Request,
    category: RequestCategory,
    administrator: Administrator,
):
    admin = CurrentUser(id=administrator.id, role=Role.ADMINISTRATOR)
    request_row.request_category_id = category.id
    db_session.add(request_row)
    await db_session.flush()

    await RequestCRUD.update_request(
        request_row.id,
        RequestUpdate(priority_score=75.0),
        db_session,
        admin,
        changed_by_administrator_id=admin.id,
    )

    result = await db_session.execute(
        select(RequestClassificationHistory).where(
            RequestClassificationHistory.request_id == request_row.id
        )
    )
    assert result.scalars().all() == []


@pytest.mark.asyncio
async def test_update_request_records_new_override_when_category_reassigned(
    db_session: AsyncSession,
    request_row: Request,
    category: RequestCategory,
    other_category: RequestCategory,
    administrator: Administrator,
):
    admin = CurrentUser(id=administrator.id, role=Role.ADMINISTRATOR)
    request_row.request_category_id = category.id
    db_session.add(request_row)
    await db_session.flush()

    await RequestCRUD.update_request(
        request_row.id,
        RequestUpdate(request_category_id=other_category.id),
        db_session,
        admin,
        changed_by_administrator_id=admin.id,
    )

    result = await db_session.execute(
        select(RequestClassificationHistory).where(
            RequestClassificationHistory.request_id == request_row.id
        )
    )
    rows = result.scalars().all()
    assert len(rows) == 1
    assert rows[0].predicted_category_id == other_category.id


# ---------------------------------------------------------------------------
# ck_classification_history_operator_actor: DB-level enforcement
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_operator_row_with_no_actor_is_rejected_by_db(
    db_session: AsyncSession, request_row: Request, category: RequestCategory
):
    with pytest.raises(IntegrityError):
        await RequestClassificationHistoryCRUD.record(
            request_id=request_row.id,
            classifier_name=ClassifierName.OPERATOR,
            db=db_session,
            predicted_category_id=category.id,
        )


@pytest.mark.asyncio
async def test_operator_row_with_both_actors_is_rejected_by_db(
    db_session: AsyncSession,
    request_row: Request,
    category: RequestCategory,
    administrator: Administrator,
    department_staff: DepartmentStaff,
):
    with pytest.raises(IntegrityError):
        await RequestClassificationHistoryCRUD.record(
            request_id=request_row.id,
            classifier_name=ClassifierName.OPERATOR,
            db=db_session,
            predicted_category_id=category.id,
            overridden_by_staff_id=department_staff.id,
            overridden_by_administrator_id=administrator.id,
        )


@pytest.mark.asyncio
async def test_tfidf_row_with_an_actor_is_rejected_by_db(
    db_session: AsyncSession, request_row: Request, administrator: Administrator
):
    with pytest.raises(IntegrityError):
        await RequestClassificationHistoryCRUD.record(
            request_id=request_row.id,
            classifier_name=ClassifierName.TFIDF,
            db=db_session,
            confidence=0.5,
            overridden_by_administrator_id=administrator.id,
        )


@pytest.mark.asyncio
async def test_system_row_with_an_actor_is_rejected_by_db(
    db_session: AsyncSession, request_row: Request, department_staff: DepartmentStaff
):
    with pytest.raises(IntegrityError):
        await RequestClassificationHistoryCRUD.record(
            request_id=request_row.id,
            classifier_name=ClassifierName.SYSTEM,
            db=db_session,
            error_message="boom",
            overridden_by_staff_id=department_staff.id,
        )
