"""Hybrid TF-IDF -> LLM request classification (issue #20 integration).

Ömer's decided flow: try TfidfClassifier first (free); if it abstains, try
LLMClassifier (paid); if that also abstains, the request falls through to a
human operator. classify() never raises for an abstain at any step -- a
ClassificationResult with final_category_id=None simply means "nobody
found a category", which is the operator-review case the hybrid flow is
built around, not an error.

classify() records every step it tried (ClassificationResult.attempts),
not just the one that won, because RequestClassificationHistory is an
audit trail of attempts -- see classify_request_task in
src/tasks/categories/request.py, which is what actually writes those rows
and updates Request.request_category_id/department_id. This service owns
running the classifiers and resolving their category *names* to
RequestCategory ids (hence the `db` parameter); it does not touch Request
or RequestClassificationHistory itself.

Data-sharing note (KVKK / third-party disclosure): when TfidfClassifier
abstains, the citizen's raw request text (Request.description, verbatim --
whatever they typed, unredacted) is sent to Anthropic's API as part of the
LLMClassifier().classify(text) call below. This is the one point in the
whole hybrid flow where a citizen's own words leave this system's
infrastructure for a third-party service; see src/services/llm_classifier.py's
module docstring for how that call is made (prompt injection handling,
no logging of the text by this codebase) but not for whether Anthropic's
own data-handling terms satisfy this municipality's own KVKK obligations --
that is a policy decision, not something this module can decide on its own.

TfidfClassifier needs to be fit on data/labeled_requests_train.csv before
it can predict, and refitting it on every single classify() call would
mean re-fitting the same vectorizer + logistic regression per incoming
request -- wasteful, and it only gets slower as the training set grows. It
is fit once, lazily, the first time classify() runs in this process, and
kept as a module-level singleton for the rest of the worker's life -- see
_get_tfidf_classifier(). Before that first fit, the same call also picks
TfidfClassifier's `C` via tfidf_classifier.select_c -- a validation split
carved out of the training data, scored per candidate -- rather than
falling through to TfidfClassifier's own unvalidated default (`C=1.0`);
this used to be exactly what happened here, silently, while
scripts/compare_classifiers.py's own independent copy of this same search
had all along been selecting a very different C=30 on the same training
data. select_c's result is cached alongside the fitted classifier
(_tfidf_selected_c) for the same reason the classifier itself is cached --
one validation search per worker process, not one per request. LLMClassifier
is not a singleton: constructing it is cheap (no network call, no fitting),
so a fresh instance per call is simplest and keeps its (small) internal
per-instance token-usage counters from being shared across unrelated
requests.
"""

import csv
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import select

from src.constants.classifier_name import ClassifierName
from src.models.categories.sqlmodels.request_category import RequestCategory
from src.services.llm_classifier import LLMClassifier
from src.services.tfidf_classifier import TfidfClassifier
from src.services.tfidf_classifier import select_c as _select_tfidf_c

logger = logging.getLogger(__name__)

_TRAIN_DATA_PATH = Path("data/labeled_requests_train.csv")

_tfidf_classifier: Optional[TfidfClassifier] = None
# The C select_c chose the one time it ran -- kept alongside the fitted
# classifier mainly so it shows up in logs/introspection, not because
# anything re-reads it.
_tfidf_selected_c: Optional[float] = None


def _load_training_rows(path: Path = _TRAIN_DATA_PATH) -> Tuple[List[str], List[str]]:
    """(texts, categories) for the non-spam rows of the training CSV --
    "-" isn't a real category, and spam detection is a separate concern
    this classifier doesn't address (mirrors
    scripts/compare_classifiers.py's _load_labeled_rows).
    """
    texts: List[str] = []
    categories: List[str] = []
    with path.open(newline="", encoding="utf-8") as csv_file:
        for row in csv.DictReader(csv_file):
            if row["is_spam"] == "1":
                continue
            texts.append(row["text"])
            categories.append(row["category"])
    return texts, categories


def _get_tfidf_classifier() -> TfidfClassifier:
    """The fit-once, process-lifetime TfidfClassifier singleton -- see the
    module docstring. Importing this module never touches the training
    CSV or fits anything; only the first classify() call in a given worker
    process pays that cost (both select_c's validation search and the
    final fit on the full training set).
    """
    global _tfidf_classifier, _tfidf_selected_c
    if _tfidf_classifier is None:
        texts, categories = _load_training_rows()
        _tfidf_selected_c = _select_tfidf_c(texts, categories)
        _tfidf_classifier = TfidfClassifier(C=_tfidf_selected_c).fit(texts, categories)
    return _tfidf_classifier


@dataclass(frozen=True)
class ClassificationAttempt:
    """One step's outcome -- always present in
    ClassificationResult.attempts, whether or not it found a category."""

    classifier_name: ClassifierName
    category_id: Optional[str]
    confidence: Optional[float]
    second_category_id: Optional[str] = None
    second_confidence: Optional[float] = None


@dataclass(frozen=True)
class ClassificationResult:
    """Everything classify() did for one request: every step it tried, in
    order (`attempts`), and which one -- if any -- actually found a
    category. `final_category_id`/`final_classifier_name` are both None
    when every step abstained: the request falls through to a human
    operator, and that is not a failure of classify() itself.
    """

    attempts: List[ClassificationAttempt] = field(default_factory=list)
    final_classifier_name: Optional[ClassifierName] = None
    final_category_id: Optional[str] = None


class HybridClassificationService:
    """TF-IDF-then-LLM classification, per Ömer's decided flow -- see the
    module docstring.
    """

    @staticmethod
    async def classify(text: str, db: AsyncSession) -> ClassificationResult:
        attempts: List[ClassificationAttempt] = []

        tfidf_category, tfidf_confidence = (
            _get_tfidf_classifier().predict_with_confidence(text)
        )
        tfidf_category_id = await HybridClassificationService._category_id(
            tfidf_category, db
        )
        attempts.append(
            ClassificationAttempt(
                classifier_name=ClassifierName.TFIDF,
                category_id=tfidf_category_id,
                confidence=tfidf_confidence,
            )
        )
        if tfidf_category_id is not None:
            return ClassificationResult(
                attempts=attempts,
                final_classifier_name=ClassifierName.TFIDF,
                final_category_id=tfidf_category_id,
            )

        llm_detail = LLMClassifier().classify(text)
        llm_category_id = await HybridClassificationService._category_id(
            llm_detail.category if llm_detail.accepted else None, db
        )
        second_category_id = await HybridClassificationService._category_id(
            llm_detail.second_category, db
        )
        attempts.append(
            ClassificationAttempt(
                classifier_name=ClassifierName.LLM,
                category_id=llm_category_id,
                confidence=llm_detail.confidence,
                second_category_id=second_category_id,
                second_confidence=llm_detail.second_confidence,
            )
        )
        if llm_category_id is not None:
            return ClassificationResult(
                attempts=attempts,
                final_classifier_name=ClassifierName.LLM,
                final_category_id=llm_category_id,
            )

        return ClassificationResult(attempts=attempts)

    @staticmethod
    async def _category_id(
        category_name: Optional[str], db: AsyncSession
    ) -> Optional[str]:
        """RequestCategory.id for a classifier's category *name* -- None
        when the classifier abstained (category_name is None) or named a
        category that has no matching row (e.g. the taxonomy and the
        seeded RequestCategory rows have drifted out of sync; logged, not
        raised, since a request must never be lost over a data mismatch).
        """
        if category_name is None:
            return None

        result = await db.execute(
            select(RequestCategory.id).where(
                RequestCategory.name == category_name,
                RequestCategory.deleted_at.is_(None),
            )
        )
        category_id = result.scalar()
        if category_id is None:
            logger.warning(
                "Classifier named category %r with no matching RequestCategory row",
                category_name,
            )
        return category_id
