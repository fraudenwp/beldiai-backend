"""TF-IDF + Logistic Regression baseline classifier for request category.

The classic-ML baseline in the issue #20 comparison (see
scripts/compare_classifiers.py), scored against RuleBasedClassifier before
either is considered for production and before the (separately
budget-gated) LLM-based approach is evaluated.

Lives in services/ for the same reason request_classification.py and
rule_based_classifier.py do -- per the Layers section of the README, this is
where logic sits that is neither a crud/controller endpoint nor a Taskiq
task. Deliberately dataset-agnostic: this module only knows `fit(texts,
categories)` / `predict`, never data/labeled_requests_train.csv or its CSV
columns -- reading and filtering that file is scripts/compare_classifiers.py's
job, not this classifier's. That agnosticism extends to `C`: this class does
not pick or default-tune it against any particular dataset (doing so here
would bake a hyperparameter choice into the classifier that was actually
fit to whatever data the caller happens to be using), it only exposes it.
See scripts/compare_classifiers.py's `_select_tfidf_c` for how the
comparison script chooses `C` -- on a validation split carved out of the
training set, never on the test set.
"""

from typing import List, Optional

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

from src.utils.turkish_text import normalize

_DEFAULT_CONFIDENCE_THRESHOLD = 0.5
# sklearn's own LogisticRegression default -- deliberately *not* tuned to
# any dataset here; see the module docstring.
_DEFAULT_C = 1.0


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
        if not self._fitted:
            raise RuntimeError("TfidfClassifier.fit must be called before predicting")
        if not texts:
            return []

        features = self._vectorizer.transform(texts)
        probabilities = self._model.predict_proba(features)
        classes = self._model.classes_

        predictions: List[Optional[str]] = []
        for row in probabilities:
            best_index = row.argmax()
            predictions.append(
                str(classes[best_index])
                if row[best_index] >= self._confidence_threshold
                else None
            )
        return predictions
