"""Seed the 7 request categories (data/categories.json) and their responsible
departments (data/departments.json) as real DB rows, and link each category
to its department via RequestCategory.default_department_id (issue #20
hybrid classification integration).

Usage (inside the web container):

    python -m scripts.seed_categories_and_departments

Idempotent: re-running it only creates rows that don't already exist (by
name) and re-points default_department_id at the same department either
way, so it is safe to run again after a deploy.

Why this needs a hardcoded mapping, not just a name lookup:
data/departments.json is not one municipality's department directory -- it
mixes real departments from four different municipalities (İstanbul,
Ankara, İzmir and Sarıyer büyükşehir/ilçe belediyeleri), collected as
keyword-source material for RuleBasedClassifier's index (see
src/services/rule_based_classifier.py). data/categories.json's
`responsible_department` strings ("Fen İşleri Müdürlüğü", "Ulaşım
Dairesi", "İSKİ / ASKİ / İZSU", ...) are that file's own hand-written
convenience labels and mostly don't exactly match any single
departments.json entry -- and several categories have matches in more than
one municipality (e.g. "Fen İşleri" exists for both İstanbul and Ankara).
There is no name-matching rule that resolves this on its own, so
_CATEGORY_TO_DEPARTMENT_NAME below makes the choice explicit and reviewable
instead of picking arbitrarily at import time: İstanbul Büyükşehir
Belediyesi's departments are used for every category it covers (6 of 7),
falling back to Sarıyer Belediyesi's for Sokak Hayvanları (animal control),
which İstanbul's entries in this dataset don't cover at all -- a division
between büyükşehir and ilçe belediyesi that also reflects how it actually
works.

This is seed data for this project's demo/dev environment, built from a
labeled training dataset (see data/labeled_requests.csv's own commit
history) -- a real deployment for an actual municipality would seed its own
real department list instead, likely through the existing Department/
RequestCategory CRUD endpoints rather than this script.
"""

import asyncio
import json
from pathlib import Path
from typing import Dict, List, Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import select

from src.database import SessionLocal
from src.models.categories.sqlmodels.department import Department
from src.models.categories.sqlmodels.request_category import RequestCategory

_CATEGORIES_PATH = Path("data/categories.json")
_DEPARTMENTS_PATH = Path("data/departments.json")

# category name -> exact `department` field value in data/departments.json.
# See the module docstring for why this can't be derived automatically.
_CATEGORY_TO_DEPARTMENT_NAME: Dict[str, str] = {
    "Altyapı": "Fen İşleri Dairesi Başkanlığı",
    "Temizlik": "Temizlik İşleri Dairesi Başkanlığı",
    "Park ve Bahçeler": "Park Bahçe ve Yeşil Alanlar Dairesi Başkanlığı",
    "Zabıta": "Zabıta Dairesi Başkanlığı",
    "Ulaşım": "Ulaşım Dairesi Başkanlığı",
    "Su ve Kanalizasyon": "İSKİ",
    "Sokak Hayvanları": "Veteriner İşleri Müdürlüğü",
}


def _load_category_names(path: Path = _CATEGORIES_PATH) -> List[str]:
    return sorted(json.loads(path.read_text(encoding="utf-8")).keys())


def _load_department_entries(path: Path = _DEPARTMENTS_PATH) -> List[Dict[str, object]]:
    return json.loads(path.read_text(encoding="utf-8"))


def _department_responsibility(
    department_name: str, entries: List[Dict[str, object]]
) -> Optional[str]:
    for entry in entries:
        if entry["department"] == department_name:
            return str(entry["responsibility"])
    return None


async def _get_or_create_department(
    name: str, description: Optional[str], db: AsyncSession
) -> Department:
    existing = (
        (await db.execute(select(Department).where(Department.name == name)))
        .scalars()
        .one_or_none()
    )
    if existing is not None:
        return existing

    department = Department(name=name, description=description, is_active=True)
    db.add(department)
    await db.flush()
    return department


async def _get_or_create_category(name: str, db: AsyncSession) -> RequestCategory:
    existing = (
        (await db.execute(select(RequestCategory).where(RequestCategory.name == name)))
        .scalars()
        .one_or_none()
    )
    if existing is not None:
        return existing

    category = RequestCategory(name=name)
    db.add(category)
    await db.flush()
    return category


async def seed_categories_and_departments(
    db: Optional[AsyncSession] = None,
) -> List[str]:
    """Run the seed. `db` is injectable so tests can run it against the
    isolated test-transaction session instead of opening a real connection
    via SessionLocal -- the CLI entrypoint (main(), below) never passes one.
    """
    if db is not None:
        return await _seed(db)
    async with SessionLocal() as session:
        return await _seed(session)


async def _seed(db: AsyncSession) -> List[str]:
    category_names = _load_category_names()
    department_entries = _load_department_entries()

    missing = [
        name for name in category_names if name not in _CATEGORY_TO_DEPARTMENT_NAME
    ]
    if missing:
        raise RuntimeError(
            "No department mapping for categories: "
            f"{missing} -- add them to _CATEGORY_TO_DEPARTMENT_NAME."
        )

    summary: List[str] = []
    for category_name in category_names:
        department_name = _CATEGORY_TO_DEPARTMENT_NAME[category_name]
        responsibility = _department_responsibility(department_name, department_entries)

        department = await _get_or_create_department(
            department_name, responsibility, db
        )
        category = await _get_or_create_category(category_name, db)
        category.default_department_id = department.id
        db.add(category)

        summary.append(f"{category_name} -> {department_name}")

    await db.commit()
    return summary


def main() -> int:
    for line in asyncio.run(seed_categories_and_departments()):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
