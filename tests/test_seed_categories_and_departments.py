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
