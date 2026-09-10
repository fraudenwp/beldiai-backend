"""Per-category evaluation for request classification.

No classifier exists yet -- this module only scores predictions once one
does (issue #20). It lives here rather than next to a future model in
tasks/ because it is not a background job either; per the Layers section of
the README, services/ is where logic sits that is neither a crud/controller
endpoint nor a Taskiq task.

A single averaged precision/recall/f1 hides classes a model is quietly bad
at behind classes it is good at. That matters more here than for a generic
multi-class problem: category drives department routing, so a model that
scores well on average but never gets a low-support category (e.g. "Sokak
Hayvanları") right would look fine overall while consistently misrouting
that category's complaints. Metrics are therefore reported per category,
never pooled into one number.

A prediction can be `None` -- the model abstaining because it landed below
its confidence threshold, rather than committing to a wrong category. An
abstained sample is not a wrong guess, so it is not counted as a false
negative; it is tracked separately on `ClassMetrics.abstained` and rolled up
across categories by `RequestClassificationEvaluator.abstention_rate`.
"""

from dataclasses import dataclass
from typing import Dict, List, Optional


@dataclass(frozen=True)
class ClassMetrics:
    """Precision/recall/f1 for one category, plus its support (how many
    ground-truth rows actually belong to it) and how many of those the model
    abstained on instead of guessing wrong.
    """

    precision: float
    recall: float
    f1: float
    support: int
    abstained: int


class RequestClassificationEvaluator:
    @staticmethod
    def evaluate(
        y_true: List[str], y_pred: List[Optional[str]]
    ) -> Dict[str, ClassMetrics]:
        """Precision/recall/f1/support/abstained for every category seen in
        either y_true or y_pred.

        y_true and y_pred must be the same length and pair up positionally:
        sample i's ground-truth label is y_true[i], its predicted label is
        y_pred[i]. A `None` in y_pred means the model abstained on that
        sample; it counts toward that sample's true category's `abstained`,
        not its `recall`/`f1`.
        """
        if len(y_true) != len(y_pred):
            raise ValueError("y_true and y_pred must be the same length")

        categories = sorted(set(y_true) | {pred for pred in y_pred if pred is not None})
        return {
            category: RequestClassificationEvaluator._metrics_for(
                category, y_true, y_pred
            )
            for category in categories
        }

    @staticmethod
    def abstention_rate(y_pred: List[Optional[str]]) -> float:
        """Fraction of all predictions that abstained (None), across every
        category. 0.0 for an empty prediction list.
        """
        if not y_pred:
            return 0.0
        return sum(1 for pred in y_pred if pred is None) / len(y_pred)

    @staticmethod
    def _metrics_for(
        category: str, y_true: List[str], y_pred: List[Optional[str]]
    ) -> ClassMetrics:
        true_positive = sum(
            1
            for true, pred in zip(y_true, y_pred)
            if true == category and pred == category
        )
        false_positive = sum(
            1
            for true, pred in zip(y_true, y_pred)
            if true != category and pred == category
        )
        false_negative = sum(
            1
            for true, pred in zip(y_true, y_pred)
            if true == category and pred is not None and pred != category
        )
        abstained = sum(
            1 for true, pred in zip(y_true, y_pred) if true == category and pred is None
        )
        support = sum(1 for true in y_true if true == category)

        precision = (
            true_positive / (true_positive + false_positive)
            if (true_positive + false_positive)
            else 0.0
        )
        recall = (
            true_positive / (true_positive + false_negative)
            if (true_positive + false_negative)
            else 0.0
        )
        f1 = (
            2 * precision * recall / (precision + recall)
            if (precision + recall)
            else 0.0
        )
        return ClassMetrics(
            precision=precision,
            recall=recall,
            f1=f1,
            support=support,
            abstained=abstained,
        )
