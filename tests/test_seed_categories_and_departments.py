"""Tests for scripts/seed_categories_and_departments.py.

Runs the seed against the isolated test-transaction session (see
seed_categories_and_departments()'s injectable `db` parameter) -- never
against a real database connection.
"""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import select

from scripts.seed_categories_and_departments import (
    _CATEGORY_TO_DEPARTMENT_NAME,
    _average_default_priority,
    _load_categories_json,
    _load_category_names,
    seed_categories_and_departments,
)
from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.request_category import RequestCategory


@pytest.mark.asyncio
async def test_seeds_all_seven_categories_and_departments(db_session: AsyncSession):
    await seed_categories_and_departments(db=db_session)

    category_names = _load_category_names()
    assert len(category_names) == 7

    categories = (await db_session.execute(select(RequestCategory))).scalars().all()
    assert {category.name for category in categories} == set(category_names)

    departments = (await db_session.execute(select(Department))).scalars().all()
    assert {department.name for department in departments} == set(
        _CATEGORY_TO_DEPARTMENT_NAME.values()
    )


@pytest.mark.asyncio
async def test_every_category_gets_a_default_department(db_session: AsyncSession):
    await seed_categories_and_departments(db=db_session)

    categories = (await db_session.execute(select(RequestCategory))).scalars().all()
    for category in categories:
        assert category.default_department_id is not None

    department_ids = {
        department.id
        for department in (await db_session.execute(select(Department))).scalars().all()
    }
    for category in categories:
        assert category.default_department_id in department_ids


@pytest.mark.asyncio
async def test_running_twice_does_not_create_duplicates(db_session: AsyncSession):
    await seed_categories_and_departments(db=db_session)
    await seed_categories_and_departments(db=db_session)

    categories = (await db_session.execute(select(RequestCategory))).scalars().all()
    departments = (await db_session.execute(select(Department))).scalars().all()

    assert len(categories) == 7
    assert len(departments) == 7


@pytest.mark.asyncio
async def test_returns_a_human_readable_summary_line_per_category(
    db_session: AsyncSession,
):
    summary = await seed_categories_and_departments(db=db_session)

    assert len(summary) == 7
    for category_name, department_name in _CATEGORY_TO_DEPARTMENT_NAME.items():
        assert f"{category_name} -> {department_name}" in summary


# ---------------------------------------------------------------------------
# default_priority: computed from data/categories.json's per-sub_category
# values, since RequestCategory has no finer granularity to store them at
# directly -- see _average_default_priority's own docstring and the module
# docstring for why this aggregation exists at all.
# ---------------------------------------------------------------------------


def test_average_default_priority_rounds_the_mean():
    # (4+4+3+5)/4 = 4.0 exactly -- no rounding ambiguity to worry about here.
    assert (
        _average_default_priority(
            {
                "sub_categories": [
                    {"default_priority": 4},
                    {"default_priority": 4},
                    {"default_priority": 3},
                    {"default_priority": 5},
                ]
            }
        )
        == 4
    )
    # (3+2+3)/3 = 2.667 -> rounds up to 3.
    assert (
        _average_default_priority(
            {
                "sub_categories": [
                    {"default_priority": 3},
                    {"default_priority": 2},
                    {"default_priority": 3},
                ]
            }
        )
        == 3
    )
    # (2+2+2)/3 = 2.0 exactly -> stays 2, not nudged up by rounding.
    assert (
        _average_default_priority(
            {
                "sub_categories": [
                    {"default_priority": 2},
                    {"default_priority": 2},
                    {"default_priority": 2},
                ]
            }
        )
        == 2
    )


def test_average_default_priority_of_single_sub_category_is_that_value():
    assert _average_default_priority({"sub_categories": [{"default_priority": 5}]}) == 5


def test_average_default_priority_is_none_without_sub_categories():
    # None, not 0 or some floor -- an unconfigured baseline is a different
    # fact than a deliberately low one (see the function's own docstring).
    assert _average_default_priority({"sub_categories": []}) is None
    assert _average_default_priority({}) is None


def test_average_default_priority_matches_real_categories_json():
    # Pins the actual computed values against data/categories.json as it
    # exists today, the same way test_seeds_all_seven_categories_and_departments
    # pins the real category/department names -- a change to categories.json's
    # sub_category priorities should be a deliberate, visible diff here, not
    # a silent drift nobody notices.
    categories_json = _load_categories_json()
    expected = {
        "Altyapı": 4,
        "Temizlik": 3,
        "Park ve Bahçeler": 2,
        "Zabıta": 3,
        "Ulaşım": 3,
        "Su ve Kanalizasyon": 5,
        "Sokak Hayvanları": 4,
    }
    assert set(expected) == set(categories_json)
    for category_name, expected_priority in expected.items():
        assert (
            _average_default_priority(categories_json[category_name])
            == expected_priority
        )


@pytest.mark.asyncio
async def test_every_category_gets_a_default_priority(db_session: AsyncSession):
    await seed_categories_and_departments(db=db_session)

    categories_json = _load_categories_json()
    categories = (await db_session.execute(select(RequestCategory))).scalars().all()
    assert len(categories) == 7
    for category in categories:
        assert category.default_priority == _average_default_priority(
            categories_json[category.name]
        )


@pytest.mark.asyncio
async def test_default_priority_is_recomputed_consistently_on_rerun(
    db_session: AsyncSession,
):
    await seed_categories_and_departments(db=db_session)
    first = {
        category.name: category.default_priority
        for category in (await db_session.execute(select(RequestCategory))).scalars()
    }

    await seed_categories_and_departments(db=db_session)
    second = {
        category.name: category.default_priority
        for category in (await db_session.execute(select(RequestCategory))).scalars()
    }

    assert first == second
