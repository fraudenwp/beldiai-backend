"""Keyword-based baseline classifier for request category.

The free, zero-training baseline in the issue #20 comparison (see
scripts/compare_classifiers.py): predicts a category purely from keyword
overlap between the request text and two hand-authored sources --
data/categories.json's sub-category names, and the example complaints listed
per department in data/departments.json. No model, no training data beyond
those two files.

Lives in services/ rather than tasks/ for the same reason
request_classification.py does: it is not a background job, and per the
Layers section of the README this is where logic sits that is neither a
crud/controller endpoint nor a Taskiq task.

Unlike RequestClassificationEvaluator, this class is not a bag of
@staticmethods -- it holds derived state (the keyword index built once from
the two JSON files) that every prediction reuses, which is exactly what an
instance is for.
"""

import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Set

from src.utils.turkish_text import normalize

_CATEGORIES_PATH = Path("data/categories.json")
_DEPARTMENTS_PATH = Path("data/departments.json")

# data/departments.json's "department" field names the same real-world
# function differently per municipality (e.g. "Fen İşleri Dairesi
# Başkanlığı" vs. the "Fen İşleri Müdürlüğü" that data/categories.json's
# sub-categories point to). These substrings are how a department row is
# matched back to the category it belongs to; a department with none of
# them (fire brigade, cemeteries, social services, ...) has no counterpart
# in categories.json's seven categories and is skipped.
_CATEGORY_DEPARTMENT_HINTS: Dict[str, List[str]] = {
    "Altyapı": ["Fen İşleri"],
    "Temizlik": ["Temizlik İşleri"],
    "Park ve Bahçeler": ["Park"],
    "Zabıta": ["Zabıta"],
    "Ulaşım": ["Ulaşım", "EGO"],
    "Su ve Kanalizasyon": ["İSKİ", "ASKİ", "İZSU"],
    "Sokak Hayvanları": ["Veteriner"],
}

# Single- and two-letter tokens are almost always function words ("ve",
# "bir", ...) rather than domain keywords, so they are dropped instead of
# risking a match on every other request text.
_MIN_KEYWORD_LENGTH = 3

_WORD_PATTERN = re.compile(r"[^\W\d_]+", re.UNICODE)


def _words(text: str) -> Set[str]:
    return {
        match.group(0)
        for match in _WORD_PATTERN.finditer(normalize(text))
        if len(match.group(0)) >= _MIN_KEYWORD_LENGTH
    }


def _department_category(department_name: str) -> Optional[str]:
    for category, hints in _CATEGORY_DEPARTMENT_HINTS.items():
        if any(hint in department_name for hint in hints):
            return category
    return None


def _build_keyword_index(
    categories_path: Path = _CATEGORIES_PATH,
    departments_path: Path = _DEPARTMENTS_PATH,
) -> Dict[str, Set[str]]:
    """category -> keyword set, from categories.json's sub-category names
    and departments.json's example complaints for that category's
    responsible department(s).
    """
    keywords: Dict[str, Set[str]] = {}

    categories = json.loads(categories_path.read_text(encoding="utf-8"))
    for category, body in categories.items():
        bucket = keywords.setdefault(category, set())
        for sub_category in body.get("sub_categories", []):
            bucket |= _words(sub_category["name"])

    departments = json.loads(departments_path.read_text(encoding="utf-8"))
    for entry in departments:
        category = _department_category(entry["department"])
        if category is None:
            continue
        bucket = keywords.setdefault(category, set())
        for complaint in entry.get("example_complaints", []):
            bucket |= _words(complaint)

    return keywords


class RuleBasedClassifier:
    """Predicts by keyword overlap: the category whose keyword set shares
    the most words with the request text wins. Abstains (returns None) when
    no category's keywords match at all -- with nothing but keyword
    overlap to go on, "no evidence" has no principled way to be turned into
    a guess, so it is left for RequestClassificationEvaluator's abstain
    handling instead of picking arbitrarily.
    """

    def __init__(self, keyword_index: Optional[Dict[str, Set[str]]] = None) -> None:
        self._keyword_index = (
            keyword_index if keyword_index is not None else _build_keyword_index()
        )

    def predict(self, text: str) -> Optional[str]:
        text_words = _words(text)
        if not text_words:
            return None

        best_category: Optional[str] = None
        best_score = 0
        for category, keywords in sorted(self._keyword_index.items()):
            score = len(text_words & keywords)
            if score > best_score:
                best_score = score
                best_category = category
        return best_category

    def predict_all(self, texts: List[str]) -> List[Optional[str]]:
        return [self.predict(text) for text in texts]
