"""Priority scoring for classified requests (issue #20 PR 7).

Runs after HybridClassificationService.classify() finds a category, not as
part of it: priority scoring is a different question from "what category
is this / is it spam" -- it takes a category's outcome as a given input
(RequestCategory.default_priority) and asks a narrower one, "how urgent is
this specific request, relative to that category's usual baseline". Living
in its own module keeps that distinction visible instead of folding a
second concern into hybrid_classification.py's already-343-line file; see
src/tasks/categories/request.py's classify_request_task for where the two
are actually sequenced together.

Urgency is a third TfidfClassifier use (after category, spam) -- see that
class's module docstring for why it is safe to reuse the same class for a
third, unrelated label space. It predicts one of "2"-"5" (the same scale
data/categories.json's own default_priority values are drawn from, and the
only urgency values that appear in the labeled dataset's non-spam rows;
"1" there is is_spam's placeholder, not a real level -- see
scripts/select_confidence_thresholds.py's sweep_urgency_thresholds, which
excludes spam rows for the same reason and is how 0.5 was picked as this
classifier's confidence_threshold). Like the spam and category
classifiers, it is a lazy, lock-guarded, process-lifetime singleton
(_get_urgency_classifier), built once from the training split and cached
for the life of the worker process -- not shared with either of the other
two singletons, for the same reason spam's isn't shared with category's
(see hybrid_classification.py's module docstring): each is fit on its own
label space, and a shared instance could only ever answer one of them
correctly.

The blend: base_priority is RequestCategory.default_priority (a category
with none configured is out of scope for this module entirely -- its
caller, classify_request_task, must check for that before calling in).
When the urgency classifier is confident (clears confidence_threshold), the
predicted level nudges the base by at most one step in either direction --
not applied directly, however far the model's guess is from the baseline.
Issue #20 wants the model to be a mild correction, not a replacement for a
category's own well-understood default: an occasional confident-but-wrong
prediction should shift a request one priority level, not send it from the
bottom of the scale to the top. When the classifier abstains, the result is
base_priority itself, unchanged -- no clip, no guess, since there is
nothing to clip a low-confidence prediction *toward* that is more trustworthy
than the baseline already is.

final_priority (an int, 2-5 in practice, though the clip arithmetic itself
does not hard-code that range -- see _clip_to_base_plus_minus_one) maps
onto Request.priority_score by a flat *20: level 2->40, 3->60, 4->80,
5->100. Deliberately not a min-max stretch across the full 0-100 range
(which would put level 2 -- an ordinary low-urgency complaint, not an
extreme one -- at 0, the absolute floor): *20 leaves 0-40 unused by this
pipeline on purpose, headroom for a future, genuinely more urgent signal
this system does not have yet, and it stays trivially readable (80 means
level 4) rather than a normalized value with no obvious meaning on its own.
"""

import threading
from dataclasses import dataclass
from typing import List, Optional, Tuple

from src.services.labeled_requests import split_rows
from src.services.tfidf_classifier import TfidfClassifier
from src.services.tfidf_classifier import select_c as _select_tfidf_c

# Locked in scripts/select_confidence_thresholds.py's urgency sweep (issue
# #20 PR 6): 0.5 and 0.6 were statistically indistinguishable in quality,
# but 0.5 abstains on notably fewer requests for the same accuracy, and
# unlike spam/category, abstaining here has no offsetting benefit (no LLM
# call avoided, no operator queue skipped) -- it just means trusting
# default_priority as-is, which a request is already going to do regardless.
_URGENCY_CONFIDENCE_THRESHOLD = 0.5

# final_priority (2-5) * this = Request.priority_score. See the module
# docstring for why a flat multiplier, not a min-max stretch to 0-100.
_PRIORITY_SCALE = 20.0

_urgency_classifier: Optional[TfidfClassifier] = None
# The C select_c chose the one time it ran -- kept alongside the fitted
# classifier mainly so it shows up in logs/introspection, not because
# anything re-reads it. Mirrors hybrid_classification.py's own
# _tfidf_selected_c/_spam_selected_c.
_urgency_selected_c: Optional[float] = None
_urgency_lock = threading.Lock()


def _load_urgency_training_rows() -> Tuple[List[str], List[str]]:
    """(texts, urgency labels) for the non-spam rows of the training split
    -- spam rows' urgency column is a placeholder ("1"), never a real
    level; see the module docstring.
    """
    train_rows, _test_rows = split_rows()
    texts: List[str] = []
    urgencies: List[str] = []
    for row in train_rows:
        if row["is_spam"] == "1":
            continue
        texts.append(row["text"])
        urgencies.append(row["urgency"])
    return texts, urgencies


def _get_urgency_classifier() -> TfidfClassifier:
    """The fit-once, process-lifetime urgency TfidfClassifier singleton --
    see the module docstring. Importing this module never reads the
    dataset or fits anything; only the first score_priority() call in a
    given worker process pays that cost (both select_c's validation search
    and the final fit) -- same lazy-singleton shape as
    hybrid_classification.py's _get_tfidf_classifier/_get_spam_classifier.
    """
    global _urgency_classifier, _urgency_selected_c
    if _urgency_classifier is None:
        with _urgency_lock:
            if _urgency_classifier is None:
                texts, urgencies = _load_urgency_training_rows()
                _urgency_selected_c = _select_tfidf_c(texts, urgencies)
                _urgency_classifier = TfidfClassifier(
                    confidence_threshold=_URGENCY_CONFIDENCE_THRESHOLD,
                    C=_urgency_selected_c,
                ).fit(texts, urgencies)
    return _urgency_classifier


def predict_urgency(text: str) -> Tuple[Optional[int], float]:
    """(predicted_urgency_level, confidence). `predicted_urgency_level` is
    None when the classifier abstains (its raw label already crossed
    _URGENCY_CONFIDENCE_THRESHOLD or it did not -- see TfidfClassifier's
    abstain contract), otherwise an int even though TfidfClassifier's own
    label is a string: the class is dataset-agnostic and just returns
    whatever label string it was fit on, but every caller downstream of
    this function (the clip arithmetic, RequestPriorityHistory's
    predicted_urgency column) means it as a number, so the conversion
    happens once, here, rather than in each of them. `confidence` is
    always the model's real top probability, cleared or not -- same
    contract TfidfClassifier.predict_with_confidence itself makes, passed
    through unchanged.
    """
    label, confidence = _get_urgency_classifier().predict_with_confidence(text)
    return (int(label) if label is not None else None), confidence


def _clip_to_base_plus_minus_one(base: int, predicted: int) -> int:
    """Move `predicted` into [base - 1, base + 1] -- equivalently, clip
    (predicted - base) to [-1, +1] and add it back to `base`. Pure
    arithmetic, no awareness of urgency's actual 2-5 label range: given
    this codebase's real inputs (both `base` and `predicted` always drawn
    from {2, 3, 4, 5}), the result is provably always in that same range
    too (predicted can only pull the result down to base - 1 when
    predicted < base - 1, which given predicted's own floor of 2 is only
    reachable for base >= 4 -- base=2 has no lower level for a confident
    prediction to clip toward, since the classifier's own label floor is
    already 2). Kept unaware of that domain anyway, rather than clamping a
    second time to [2, 5], so this function's correctness does not
    quietly depend on assumptions about what a caller will ever pass it.
    """
    return max(base - 1, min(base + 1, predicted))


@dataclass(frozen=True)
class PriorityResult:
    """Everything one priority-scoring attempt produced -- for
    RequestPriorityHistoryCRUD.record() and for applying to
    Request.priority_score (see classify_request_task's
    _apply_priority_result)."""

    base_priority: int
    predicted_urgency: Optional[int]
    confidence: float
    final_priority: int

    @property
    def priority_score(self) -> float:
        return self.final_priority * _PRIORITY_SCALE


def score_priority(text: str, base_priority: int) -> PriorityResult:
    """Score one request's priority: base_priority when the urgency
    classifier abstains, otherwise base_priority nudged by at most one
    level toward the prediction. See the module docstring for the full
    rationale.
    """
    predicted_urgency, confidence = predict_urgency(text)
    final_priority = (
        base_priority
        if predicted_urgency is None
        else _clip_to_base_plus_minus_one(base_priority, predicted_urgency)
    )
    return PriorityResult(
        base_priority=base_priority,
        predicted_urgency=predicted_urgency,
        confidence=confidence,
        final_priority=final_priority,
    )
