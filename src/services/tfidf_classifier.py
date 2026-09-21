"""TF-IDF + Logistic Regression baseline classifier for request category.

The classic-ML baseline in the issue #20 comparison (see
scripts/compare_classifiers.py), scored against RuleBasedClassifier before
either is considered for production and before the (separately
budget-gated) LLM-based approach is evaluated.

Lives in services/ for the same reason request_classification.py and
rule_based_classifier.py do -- per the Layers section of the README, this is
where logic sits that is neither a crud/controller endpoint nor a Taskiq
task. Deliberately dataset-agnostic: the *class* only knows `fit(texts,
categories)` / `predict`, never data/labeled_requests_train.csv or its CSV
columns -- reading and filtering that file is each caller's job (e.g.
scripts/compare_classifiers.py, src/services/hybrid_classification.py), not
this classifier's. That agnosticism extends to `C`: TfidfClassifier itself
does not pick or default-tune it against any particular dataset (doing so
inside the class would bake a hyperparameter choice into it that was
actually fit to whatever data the caller happens to be using), it only
exposes it as a constructor argument.

`select_c` below is the one place that *does* pick `C` for a caller, given
texts/categories to pick it on: it carves a validation split out of them
(via src/utils/stratified_split.py, never touching the caller's separate
test set, if it has one) and scores each of a few candidates' macro-F1 on
that split, matching sklearn's own convention of exposing tunable
hyperparameters without silently tuning them itself. It exists once, here,
specifically so scripts/compare_classifiers.py's own comparison run and
HybridClassificationService's lazy production fit (see
hybrid_classification.py's `_get_tfidf_classifier`) both go through the same
validated hyperparameter search -- these two used to have two independent
copies of this logic, which had quietly drifted apart: production was
fitting with the unvalidated `C=1.0` default while the comparison script's
own copy had, all along, been selecting `C=30` on the exact same training
data.

`confidence_threshold` has no equivalent selection function the way `C`
has `select_c` -- but unlike `C`, it *has* been swept and validated once,
offline: scripts/select_confidence_thresholds.py measured precision/recall/
abstention across candidate thresholds on repeated stratified splits of
data/labeled_requests.csv (issue #20 PR 5) and found 0.4 the better
trade-off for category classification (0.5's macro-F1 gain over 0.4 never
cleared one seed-to-seed standard deviation, while 0.5 sent noticeably more
requests to the paid LLM step for it). That script is not re-run on every
fit -- it is a one-off measurement, not a per-caller hyperparameter search
like select_c -- so _DEFAULT_CONFIDENCE_THRESHOLD below is a validated
constant, to be revisited the same way (not "by eye") if the dataset shifts
enough to call it into question again.
"""

from typing import List, Optional, Tuple

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

from src.services.request_classification import RequestClassificationEvaluator
from src.utils.stratified_split import stratified_split
from src.utils.turkish_text import normalize

# Validated in scripts/select_confidence_thresholds.py (issue #20 PR 5), not
# picked by eye: 0.5's macro-F1 edge over 0.4 was smaller than one
# seed-to-seed standard deviation across repeated stratified splits, while
# 0.4 abstains (and so falls through to the paid LLM step) noticeably less
# often. See that script's module docstring for the full comparison.
_DEFAULT_CONFIDENCE_THRESHOLD = 0.4
# sklearn's own LogisticRegression default -- deliberately *not* tuned to
# any dataset here; see the module docstring. Only used as select_c's own
# fallback confidence_threshold and as TfidfClassifier's constructor
# default for a caller that never calls select_c at all (e.g. a unit test).
_DEFAULT_C = 1.0

# Candidates select_c chooses among, and the validation split it carves out
# of whatever training data it is given to score them -- fixed seed so a
# re-run against the same data reproduces the same choice.
_C_CANDIDATES: List[float] = [1, 5, 10, 30, 100]
_VALIDATION_SIZE = 0.2
_VALIDATION_SEED = 42


class TfidfClassifier:
    """TF-IDF features over a Logistic Regression classifier.

    Call fit() with training texts/categories before predicting. A
    prediction is only trusted when predict_proba's top class clears
    `confidence_threshold`; below it the classifier abstains (returns None)
    rather than committing to a low-confidence guess, matching
    RequestClassificationEvaluator's abstain handling.
    """

    def __init__(
        self,
        confidence_threshold: float = _DEFAULT_CONFIDENCE_THRESHOLD,
        C: float = _DEFAULT_C,
    ) -> None:
        self._confidence_threshold = confidence_threshold
        self._vectorizer = TfidfVectorizer(preprocessor=normalize)
        # class_weight="balanced" matters here: the dataset has 12-22 rows
        # per category, and an unweighted fit would quietly favor the
        # bigger categories. random_state pins the solver's tie-breaking so
        # a re-run of the comparison script reproduces the same predictions.
        #
        # C controls how sharply predict_proba's top class separates from
        # the rest -- lower C (more L2 regularization) tends to leave every
        # class's probability closer to uniform, which matters a lot for a
        # confidence_threshold-based abstain decision even though it barely
        # moves the argmax prediction itself. Pick it via a validation
        # split, not by eye -- see the module docstring.
        self._model = LogisticRegression(
            max_iter=1000, class_weight="balanced", random_state=42, C=C
        )
        self._fitted = False

    def fit(self, texts: List[str], categories: List[str]) -> "TfidfClassifier":
        features = self._vectorizer.fit_transform(texts)
        self._model.fit(features, categories)
        self._fitted = True
        return self

    def predict(self, text: str) -> Optional[str]:
        return self.predict_all([text])[0]

    def predict_all(self, texts: List[str]) -> List[Optional[str]]:
        return [
            category
            for category, _confidence in self.predict_with_confidence_all(texts)
        ]

    def predict_with_confidence(self, text: str) -> Tuple[Optional[str], float]:
        """(category, confidence) for one text. `category` follows predict()'s
        abstain contract (None below confidence_threshold), but `confidence`
        is always the model's actual top probability, cleared or not -- a
        caller that wants to know *why* this abstained (e.g.
        HybridClassificationService's audit trail) isn't left with nothing.
        """
        return self.predict_with_confidence_all([text])[0]

    def predict_with_confidence_all(
        self, texts: List[str]
    ) -> List[Tuple[Optional[str], float]]:
        if not self._fitted:
            raise RuntimeError("TfidfClassifier.fit must be called before predicting")
        if not texts:
            return []

        features = self._vectorizer.transform(texts)
        probabilities = self._model.predict_proba(features)
        classes = self._model.classes_

        results: List[Tuple[Optional[str], float]] = []
        for row in probabilities:
            best_index = row.argmax()
            confidence = float(row[best_index])
            category = (
                str(classes[best_index])
                if confidence >= self._confidence_threshold
                else None
            )
            results.append((category, confidence))
        return results

    def probability_for_label(self, text: str, label: str) -> float:
        """Raw P(label) for one text. See probabilities_for_label_all."""
        return self.probabilities_for_label_all([text], label)[0]

    def probabilities_for_label_all(self, texts: List[str], label: str) -> List[float]:
        """Raw P(label) for each text, regardless of whether `label` is the
        argmax class or clears confidence_threshold -- unlike
        predict_with_confidence_all, which only ever reports the *top*
        class's probability (P(not spam) when "not spam" happens to win the
        argmax, for instance). A caller that needs one specific class's
        likelihood even when it is not winning -- e.g. hybrid
        classification's spam/suspicious bands, both cut on the spam
        class's own probability regardless of which class the argmax
        picks -- cannot get that from predict_with_confidence_all at all.
        """
        if not self._fitted:
            raise RuntimeError("TfidfClassifier.fit must be called before predicting")
        if not texts:
            return []

        features = self._vectorizer.transform(texts)
        probabilities = self._model.predict_proba(features)
        classes = list(self._model.classes_)
        if label not in classes:
            raise ValueError(f"Unknown label {label!r}; fitted classes are {classes}")
        label_index = classes.index(label)
        return [float(row[label_index]) for row in probabilities]


def select_c(
    texts: List[str],
    categories: List[str],
    confidence_threshold: float = _DEFAULT_CONFIDENCE_THRESHOLD,
    candidates: List[float] = _C_CANDIDATES,
) -> float:
    """Pick TfidfClassifier's `C` by macro-F1 on a validation split carved
    out of `texts`/`categories` -- a separate test set the caller may have
    (scripts/compare_classifiers.py's, in particular) plays no part in this,
    since tuning a hyperparameter against the same data a final comparison
    is later reported on would make that comparison's numbers meaningless.

    Shared by scripts/compare_classifiers.py's own comparison run and
    HybridClassificationService's lazy production fit -- see the module
    docstring for why this one function, not two independent copies of it.
    """
    rows = [
        {"text": text, "category": category, "is_spam": "0"}
        for text, category in zip(texts, categories)
    ]
    sub_train_rows, validation_rows = stratified_split(
        rows, test_size=_VALIDATION_SIZE, seed=_VALIDATION_SEED
    )
    sub_train_texts = [row["text"] for row in sub_train_rows]
    sub_train_categories = [row["category"] for row in sub_train_rows]
    validation_texts = [row["text"] for row in validation_rows]
    validation_categories = [row["category"] for row in validation_rows]

    best_c = candidates[0]
    best_score = -1.0
    for c in candidates:
        classifier = TfidfClassifier(
            confidence_threshold=confidence_threshold, C=c
        ).fit(sub_train_texts, sub_train_categories)
        predictions = classifier.predict_all(validation_texts)
        metrics = RequestClassificationEvaluator.evaluate(
            validation_categories, predictions
        )
        score = (
            sum(class_metrics.f1 for class_metrics in metrics.values()) / len(metrics)
            if metrics
            else 0.0
        )
        if score > best_score:
            best_score = score
            best_c = c
    return best_c
