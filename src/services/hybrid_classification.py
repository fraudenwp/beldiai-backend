"""Hybrid TF-IDF -> LLM request classification (issue #20 integration).

Ömer's decided flow: spam detection first (free), then TfidfClassifier
(free); if it abstains, try LLMClassifier (paid); if that also abstains,
the request falls through to a human operator. classify() never raises for
an abstain at any step -- a ClassificationResult with final_category_id=None
simply means "nobody found a category", which is the operator-review case
the hybrid flow is built around, not an error.

The spam step runs before anything else and, unlike the category steps,
can short-circuit the whole chain: a request classified spam with
confidence >= _SPAM_CONFIDENCE_THRESHOLD returns immediately with
is_spam=True, never reaching TfidfClassifier or (crucially, since it is
billed) LLMClassifier -- there is no point spending an Anthropic call
categorizing a request that will never be routed anywhere. Spam detection
abstaining (low confidence) is treated exactly like a confident "not spam"
verdict: classify() simply continues into the ordinary category chain
below. This is deliberate -- issue #20 calls a spam false positive (a real
citizen complaint silently dropped) far costlier than a false negative
(some spam reaching a human operator via the normal unclassified-request
path instead), so the threshold is set high (see
scripts/select_confidence_thresholds.py) and anything short of that
confidence is treated as "not spam" rather than risking that cost. The
spam step always records its own ClassificationAttempt (classifier_name=
ClassifierName.SPAM_TFIDF, category_id=None always -- spam attempts never
resolve a category), whether or not it actually found spam, for the same
audit-trail reason TFIDF/LLM attempts are recorded on abstain.

Automatic is_suspicious flagging is built but switched off
(_SUSPICIOUS_DETECTION_ENABLED). When on, a spam probability that falls
short of _SPAM_CONFIDENCE_THRESHOLD but still clears
_SUSPICIOUS_CONFIDENCE_THRESHOLD sets is_suspicious=True instead of
short-circuiting; scripts/measure_suspicious_band.py chose the [0.4, 0.8)
band on data/labeled_requests.csv. It is off because on realistic input
the band does not separate anything: half of a set of ordinary short
complaints ("Köpek saldırdı", "Otobüs gelmedi yine") landed in it, most at
the same probability, so the flag mostly meant "the text is short" and
would bury operators in false alarms. Operators can still set
is_suspicious by hand (audited like is_spam), and every SPAM_TFIDF attempt
records the raw P(spam), so the band can be re-derived from real requests
before switching this back on. When enabled, is_suspicious never
short-circuits: the request still runs the ordinary category chain and gets
routed normally, it is just flagged for an operator's attention alongside
whatever category/department/priority it ends up with. No extra
ClassificationAttempt or RequestClassificationHistory column is needed to
record *why* a request was flagged suspicious -- it is fully derivable from
the SPAM_TFIDF attempt's own `confidence` (already the raw P(spam), see
_predict_spam) falling in that band, the same fact is_spam's own row
already lets a reader derive for the >= 0.8 case.

classify() records every step it tried (ClassificationResult.attempts),
not just the one that won, because RequestClassificationHistory is an
audit trail of attempts -- see classify_request_task in
src/tasks/categories/request.py, which is what actually writes those rows
and updates Request.request_category_id/department_id.

No database session is held while the classifiers run. The caller loads
the category name -> id map up front (load_category_ids) and hands it to
classify(), which touches no connection: a first TF-IDF fit or an Anthropic
call can each take many seconds, and a burst of classifications holding a
pooled connection that long would starve every other request of the pool.
Both classifier calls also run in a worker thread (asyncio.to_thread).
TfidfClassifier and the Anthropic SDK client are synchronous; called
directly from this coroutine they would stall the Taskiq worker's entire
event loop -- every other task, citizen notifications included -- for as
long as the call takes.

The LLM is only offered categories that exist in the database. An answer
naming a category with no RequestCategory row could never be applied, so
letting the model pick one would bill a call whose result is discarded.
With no categories at all (an unseeded database) the LLM step is skipped.

Data-sharing note (KVKK / third-party disclosure): when TfidfClassifier
abstains, the citizen's raw request text (Request.description, verbatim --
whatever they typed, unredacted) is sent to Anthropic's API as part of the
LLMClassifier.classify(text) call below. This is the one point in the
whole hybrid flow where a citizen's own words leave this system's
infrastructure for a third-party service; see src/services/llm_classifier.py's
module docstring for how that call is made (prompt injection handling,
no logging of the text by this codebase) but not for whether Anthropic's
own data-handling terms satisfy this municipality's own KVKK obligations --
that is a policy decision, not something this module can decide on its own.

TfidfClassifier is fit on the train half of the labeled dataset, split in
memory by src/services/labeled_requests.py rather than read from the
generated (and gitignored) data/labeled_requests_train.csv, which a fresh
clone or an image built from one does not have. Refitting per request would
be wasteful and only get slower as the dataset grows, so it is fit once,
lazily, on the first classify() in this process and kept as a module-level
singleton -- see _get_tfidf_classifier(). That first fit also picks `C` via
tfidf_classifier.select_c on a validation split of the training data rather
than falling back to TfidfClassifier's unvalidated default (`C=1.0`), which
is exactly what production used to do while scripts/compare_classifiers.py
had been selecting `C=30` on the same data. LLMClassifier is not a
singleton: constructing it is cheap (no network call, no fitting), and a
fresh instance per call keeps its per-instance token-usage counters from
being shared across unrelated requests.

The spam classifier (_get_spam_classifier()) is a second, entirely
independent TfidfClassifier singleton, not a second use of
_get_tfidf_classifier()'s. TfidfClassifier is dataset-agnostic (see its
module docstring) -- fit(texts, labels) does not care whether `labels` is
category names or "0"/"1" spam flags -- but a single fitted instance can
only ever answer the question it was fit for. Sharing one classifier
between both roles would mean whichever singleton got built first (spam or
category, depending on which request the process happens to see first)
silently determines what the other's calls actually mean, so each gets its
own lock, its own select_c search (over the same training rows, but scored
against the is_spam label instead of category), and its own fit --
mirroring _get_tfidf_classifier() exactly, just for a different label.
"""

import asyncio
import logging
import threading
from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional, Tuple

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import select

from src.constants.classifier_name import ClassifierName
from src.models.categories.sqlmodels.request_category import RequestCategory
from src.services.labeled_requests import split_rows
from src.services.llm_classifier import LLMClassifier
from src.services.tfidf_classifier import TfidfClassifier
from src.services.tfidf_classifier import select_c as _select_tfidf_c

logger = logging.getLogger(__name__)

# Spam-detection confidence threshold, chosen in
# scripts/select_confidence_thresholds.py (issue #20 PR 5) on
# data/labeled_requests.csv's is_spam column: much higher than the category
# classifier's 0.5 because a spam false positive (a real citizen complaint
# silently dropped) is far costlier here than a spam false negative (some
# spam reaching a human operator instead).
_SPAM_CONFIDENCE_THRESHOLD = 0.8

# Lower edge of the is_suspicious band, chosen in
# scripts/measure_suspicious_band.py (issue #20 PR 6): P(spam) in
# [_SUSPICIOUS_CONFIDENCE_THRESHOLD, _SPAM_CONFIDENCE_THRESHOLD) is flagged
# suspicious rather than spam -- see the module docstring for why that
# range, not [0.5, 0.8) or [0.6, 0.8), is the one that actually holds a mix
# of true spam and true not-spam rather than being pure one way or empty.
_SUSPICIOUS_CONFIDENCE_THRESHOLD = 0.4

# Off until the band is re-derived from real requests -- see the module
# docstring for why the synthetic-data band flags ordinary complaints.
_SUSPICIOUS_DETECTION_ENABLED = False

# is_spam's CSV convention (see data/labeled_requests.csv / stratified_split)
# and therefore also TfidfClassifier's label for the spam class, since the
# spam classifier is fit on that same column verbatim -- not a display
# string, so no Turkish equivalent needed.
_SPAM_LABEL = "1"

_tfidf_classifier: Optional[TfidfClassifier] = None
# The C select_c chose the one time it ran -- kept alongside the fitted
# classifier mainly so it shows up in logs/introspection, not because
# anything re-reads it.
_tfidf_selected_c: Optional[float] = None
# classify() runs TF-IDF in worker threads, so several first calls can race
# to build the singleton; the lock keeps that to a single select_c + fit.
_tfidf_lock = threading.Lock()

_spam_classifier: Optional[TfidfClassifier] = None
_spam_selected_c: Optional[float] = None
_spam_lock = threading.Lock()


def _load_training_rows() -> Tuple[List[str], List[str]]:
    """(texts, categories) for the non-spam rows of the training split --
    "-" isn't a real category, and spam detection is a separate concern
    this classifier doesn't address.
    """
    train_rows, _test_rows = split_rows()
    texts: List[str] = []
    categories: List[str] = []
    for row in train_rows:
        if row["is_spam"] == "1":
            continue
        texts.append(row["text"])
        categories.append(row["category"])
    return texts, categories


def _load_spam_training_rows() -> Tuple[List[str], List[str]]:
    """(texts, is_spam labels) for every row of the training split -- unlike
    _load_training_rows, spam rows are not filtered out: "0"/"1" is exactly
    the label this classifier is trained to predict.
    """
    train_rows, _test_rows = split_rows()
    texts = [row["text"] for row in train_rows]
    labels = [row["is_spam"] for row in train_rows]
    return texts, labels


def _get_tfidf_classifier() -> TfidfClassifier:
    """The fit-once, process-lifetime TfidfClassifier singleton -- see the
    module docstring. Importing this module never reads the dataset or fits
    anything; only the first classify() call in a given worker process pays
    that cost (both select_c's validation search and the final fit).
    """
    global _tfidf_classifier, _tfidf_selected_c
    if _tfidf_classifier is None:
        with _tfidf_lock:
            if _tfidf_classifier is None:
                texts, categories = _load_training_rows()
                _tfidf_selected_c = _select_tfidf_c(texts, categories)
                _tfidf_classifier = TfidfClassifier(C=_tfidf_selected_c).fit(
                    texts, categories
                )
    return _tfidf_classifier


def _get_spam_classifier() -> TfidfClassifier:
    """The fit-once, process-lifetime spam-detection TfidfClassifier
    singleton -- independent of _get_tfidf_classifier's, see the module
    docstring for why sharing one instance between both roles would be
    wrong. Its own lock keeps concurrent first calls to a single select_c +
    fit, same as the category classifier's.
    """
    global _spam_classifier, _spam_selected_c
    if _spam_classifier is None:
        with _spam_lock:
            if _spam_classifier is None:
                texts, labels = _load_spam_training_rows()
                _spam_selected_c = _select_tfidf_c(texts, labels)
                _spam_classifier = TfidfClassifier(
                    confidence_threshold=_SPAM_CONFIDENCE_THRESHOLD,
                    C=_spam_selected_c,
                ).fit(texts, labels)
    return _spam_classifier


def _predict_tfidf(text: str) -> Tuple[Optional[str], float]:
    return _get_tfidf_classifier().predict_with_confidence(text)


def _predict_spam(text: str) -> float:
    """Raw P(spam) for `text` -- not predict_with_confidence, which reports
    whichever class wins the argmax (P(not spam) when "not spam" does):
    classify() needs the spam class's own probability regardless of which
    class that is, both to decide is_spam (>= _SPAM_CONFIDENCE_THRESHOLD)
    and is_suspicious ([_SUSPICIOUS_CONFIDENCE_THRESHOLD,
    _SPAM_CONFIDENCE_THRESHOLD)) -- see the module docstring.
    """
    return _get_spam_classifier().probability_for_label(text, _SPAM_LABEL)


def _resolve_category_id(
    category_name: Optional[str], category_ids: Mapping[str, str]
) -> Optional[str]:
    """RequestCategory.id for a classifier's category *name* -- None when
    the classifier abstained or named a category with no live row (the
    taxonomy and the seeded rows have drifted apart; logged, not raised,
    since a request must never be lost over a data mismatch).
    """
    if category_name is None:
        return None
    category_id = category_ids.get(category_name)
    if category_id is None:
        logger.warning(
            "Classifier named category %r with no matching RequestCategory row",
            category_name,
        )
    return category_id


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

    `is_spam=True` is a separate, mutually exclusive outcome from finding a
    category: it means the spam step short-circuited the chain, so
    `final_category_id` stays None here too, but for a different reason --
    not "nobody found a category" but "no category step ever ran". Callers
    (classify_request_task) must check `is_spam` before treating a None
    `final_category_id` as an operator-review case.

    `is_suspicious=True` is not mutually exclusive with anything else here:
    unlike is_spam it never short-circuits, so it can be True alongside a
    found final_category_id, alongside final_category_id=None (every
    category step abstained), or never at all -- see the module docstring
    for the band it is drawn from. Always False when is_spam is True: a
    request already confidently spam has no need for a second, weaker flag.
    """

    attempts: List[ClassificationAttempt] = field(default_factory=list)
    final_classifier_name: Optional[ClassifierName] = None
    final_category_id: Optional[str] = None
    is_spam: bool = False
    is_suspicious: bool = False


class HybridClassificationService:
    """TF-IDF-then-LLM classification, per Ömer's decided flow -- see the
    module docstring.
    """

    @staticmethod
    async def load_category_ids(db: AsyncSession) -> Dict[str, str]:
        """name -> id for every live RequestCategory, in one query."""
        result = await db.execute(
            select(RequestCategory.name, RequestCategory.id).where(
                RequestCategory.deleted_at.is_(None)
            )
        )
        return {name: category_id for name, category_id in result.all()}

    @staticmethod
    async def load_default_priorities(db: AsyncSession) -> Dict[str, int]:
        """id -> default_priority for every live RequestCategory that has one.

        Loaded alongside load_category_ids, before the classifiers run, so
        priority scoring needs no query afterwards -- a query there would
        open a transaction and hold its connection through the urgency
        model's call (a full fit on a worker's first request).
        """
        result = await db.execute(
            select(RequestCategory.id, RequestCategory.default_priority).where(
                RequestCategory.deleted_at.is_(None),
                RequestCategory.default_priority.is_not(None),
            )
        )
        return {category_id: priority for category_id, priority in result.all()}

    @staticmethod
    async def classify(
        text: str, category_ids: Mapping[str, str]
    ) -> ClassificationResult:
        attempts: List[ClassificationAttempt] = []

        spam_confidence = await asyncio.to_thread(_predict_spam, text)
        attempts.append(
            ClassificationAttempt(
                classifier_name=ClassifierName.SPAM_TFIDF,
                category_id=None,
                confidence=spam_confidence,
            )
        )
        if spam_confidence >= _SPAM_CONFIDENCE_THRESHOLD:
            return ClassificationResult(attempts=attempts, is_spam=True)
        is_suspicious = (
            _SUSPICIOUS_DETECTION_ENABLED
            and spam_confidence >= _SUSPICIOUS_CONFIDENCE_THRESHOLD
        )

        tfidf_category, tfidf_confidence = await asyncio.to_thread(_predict_tfidf, text)
        tfidf_category_id = _resolve_category_id(tfidf_category, category_ids)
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
                is_suspicious=is_suspicious,
            )

        if not category_ids:
            logger.warning(
                "No RequestCategory rows exist; skipping the LLM step "
                "(has scripts/seed_categories_and_departments.py been run?)"
            )
            return ClassificationResult(attempts=attempts, is_suspicious=is_suspicious)

        llm_classifier = LLMClassifier(categories=sorted(category_ids))
        llm_detail = await asyncio.to_thread(llm_classifier.classify, text)
        llm_category_id = _resolve_category_id(
            llm_detail.category if llm_detail.accepted else None, category_ids
        )
        second_category_id = _resolve_category_id(
            llm_detail.second_category, category_ids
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
                is_suspicious=is_suspicious,
            )

        return ClassificationResult(attempts=attempts, is_suspicious=is_suspicious)
