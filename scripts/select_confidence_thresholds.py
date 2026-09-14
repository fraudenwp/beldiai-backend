"""Confidence-threshold selection for issue #20's TF-IDF classifiers
(spam/category: PR 5; urgency: PR 6).

Usage:

    python -m scripts.select_confidence_thresholds

Measures, on repeated stratified splits of data/labeled_requests.csv, how
TfidfClassifier's confidence_threshold trades off precision/recall/
abstention for three different uses of the same label-agnostic class (see
src/services/tfidf_classifier.py's module docstring):

  - category classification: the seven real categories, scored by macro
    precision/recall/F1 across categories (RequestClassificationEvaluator,
    same as scripts/compare_classifiers.py).
  - spam detection: the is_spam column ("0"/"1") handed to TfidfClassifier
    as the label list in place of category -- this works because the class
    only knows fit(texts, labels), never what the labels mean. Scored by
    the "1" (spam) class's precision/recall plus the false-positive rate
    (a real complaint wrongly flagged as spam), which matters more here
    than for category classification: a citizen's request is silently
    dropped, not just misrouted to the wrong department.
  - urgency classification: the urgency column ("2"-"5") handed to
    TfidfClassifier the same way is_spam is -- priority scoring (issue #20
    PR 6) classifies urgency rather than regressing it, because
    data/categories.json's default_priority is already one of that same
    small fixed set, not a continuous value a regression model would be
    fitting against. Scored the same way as category (macro precision/
    recall/F1), since both are multiclass, unlike spam's binary-specific
    precision/recall/FPR.

A single train/test split is too small a sample on this dataset (21-40 spam
rows, 12-22 per category/urgency-level) to trust -- one wrong prediction
swings precision/recall by 10-25 points. Every number below is therefore a
mean +/- population std over several stratified splits (--seeds), not a
single split's result.

TfidfClassifier's `C` is chosen the same way scripts/compare_classifiers.py
chooses it: select_c carves a validation split out of each seed's training
data and picks whichever candidate scores best there, using its own default
confidence_threshold (0.5) regardless of which threshold is being swept --
otherwise a change in the swept threshold could also silently change which
C gets selected, confounding the comparison this script exists to make.

This script only measures; it does not decide which threshold goes to
production. The thresholds picked from a run of this script (spam: 0.8,
category: 0.4) are recorded in src/services/tfidf_classifier.py's
_DEFAULT_CONFIDENCE_THRESHOLD and src/services/hybrid_classification.py's
_SPAM_CONFIDENCE_THRESHOLD -- see those modules for the full rationale.
Urgency's threshold is not recorded anywhere yet: priority scoring has no
production consumer of it until issue #20 PR 7 wires one up, so there is
nothing yet for a chosen value to configure.
"""

import argparse
import csv
import statistics
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from src.services.request_classification import RequestClassificationEvaluator
from src.services.tfidf_classifier import TfidfClassifier
from src.services.tfidf_classifier import select_c as _select_tfidf_c
from src.utils.stratified_split import stratified_split

_DEFAULT_INPUT = Path("data/labeled_requests.csv")
# Enough distinct seeds to distinguish a fluke split from a consistent
# result on a dataset this small, without refitting (and re-selecting C)
# so many times the sweep gets slow.
_DEFAULT_SEEDS: List[int] = [1, 2, 3, 4, 5, 42, 100, 7, 13, 2024]
_DEFAULT_SPAM_THRESHOLDS: List[float] = [0.5, 0.6, 0.7, 0.8, 0.9, 0.95]
_DEFAULT_CATEGORY_THRESHOLDS: List[float] = [0.3, 0.4, 0.5, 0.6, 0.7, 0.8]
# Same candidate range as category's -- both are multiclass TF-IDF sweeps of
# comparable class count (4 urgency levels vs. 7 categories), and there is
# no prior reason to expect urgency's useful range to fall outside it.
_DEFAULT_URGENCY_THRESHOLDS: List[float] = [0.3, 0.4, 0.5, 0.6, 0.7, 0.8]
_DEFAULT_TEST_SIZE = 0.2  # matches src/services/labeled_requests.py's split

# Fixed reference point for select_c's own F1 scoring of C candidates,
# deliberately *not* tfidf_classifier.py's _DEFAULT_CONFIDENCE_THRESHOLD:
# that constant is one of the things this script exists to calibrate, so
# anchoring C-selection to it would make a future change to it silently
# shift which C gets picked here too, confounding the very comparison this
# sweep is trying to make (see the module docstring).
_C_SELECTION_CONFIDENCE_THRESHOLD = 0.5

_SPAM_LABEL = "1"
_NOT_SPAM_LABEL = "0"

_SpamMetrics = Dict[
    str, List[float]
]  # "precision"/"recall"/"fpr"/"abstain" -> per-seed values
_CategoryMetrics = Dict[
    str, List[float]
]  # "macro_precision"/"macro_recall"/"macro_f1"/"abstain" -> per-seed values


def _load_rows(path: Path) -> List[Dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as csv_file:
        return list(csv.DictReader(csv_file))


def _mean_and_std(values: List[float]) -> Tuple[float, float]:
    if not values:
        return 0.0, 0.0
    if len(values) == 1:
        return values[0], 0.0
    return statistics.mean(values), statistics.pstdev(values)


def _spam_metrics_at_threshold(
    train_texts: List[str],
    train_labels: List[str],
    test_texts: List[str],
    test_labels: List[str],
    c: float,
    threshold: float,
) -> Tuple[float, float, float, float]:
    """(precision, recall, fpr, abstention_rate) for the spam class at one
    confidence threshold. Refits at `threshold` (cheap on this dataset size)
    so predict_all's abstain contract applies at exactly the value being
    measured, rather than approximating it from a fixed-threshold fit.
    """
    classifier = TfidfClassifier(confidence_threshold=threshold, C=c).fit(
        train_texts, train_labels
    )
    predictions = classifier.predict_all(test_texts)
    metrics = RequestClassificationEvaluator.evaluate(test_labels, predictions)
    spam_metrics = metrics.get(_SPAM_LABEL)
    not_spam_metrics = metrics.get(_NOT_SPAM_LABEL)
    precision = spam_metrics.precision if spam_metrics else 0.0
    recall = spam_metrics.recall if spam_metrics else 0.0
    # FPR = actual-not-spam wrongly predicted spam / actual-not-spam total
    #     = 1 - recall("0"): RequestClassificationEvaluator already excludes
    #     abstained predictions from recall's denominator, which is exactly
    #     the exclusion an FPR figure should make too (an abstain is not a
    #     false positive).
    fpr = (
        1 - not_spam_metrics.recall
        if not_spam_metrics and not_spam_metrics.support
        else 0.0
    )
    abstention_rate = RequestClassificationEvaluator.abstention_rate(predictions)
    return precision, recall, fpr, abstention_rate


def _multiclass_metrics_at_threshold(
    train_texts: List[str],
    train_labels: List[str],
    test_texts: List[str],
    test_labels: List[str],
    c: float,
    threshold: float,
) -> Tuple[float, float, float, float]:
    """(macro_precision, macro_recall, macro_f1, abstention_rate) across all
    labels at one confidence threshold -- shared by the category and urgency
    sweeps below, unlike spam's own binary-specific helper (precision/recall/
    FPR for one named class don't generalize past two labels). Named for
    what it computes, not for category or urgency specifically: nothing in
    it is aware of what the labels mean, only that they're TfidfClassifier's
    predict_all() output scored against ground truth -- same
    dataset-agnostic spirit as TfidfClassifier itself (see its module
    docstring).
    """
    classifier = TfidfClassifier(confidence_threshold=threshold, C=c).fit(
        train_texts, train_labels
    )
    predictions = classifier.predict_all(test_texts)
    metrics = RequestClassificationEvaluator.evaluate(test_labels, predictions)
    precisions = [class_metrics.precision for class_metrics in metrics.values()]
    recalls = [class_metrics.recall for class_metrics in metrics.values()]
    f1s = [class_metrics.f1 for class_metrics in metrics.values()]
    macro_precision = statistics.mean(precisions) if precisions else 0.0
    macro_recall = statistics.mean(recalls) if recalls else 0.0
    macro_f1 = statistics.mean(f1s) if f1s else 0.0
    abstention_rate = RequestClassificationEvaluator.abstention_rate(predictions)
    return macro_precision, macro_recall, macro_f1, abstention_rate


def sweep_spam_thresholds(
    rows: List[Dict[str, str]],
    seeds: List[int],
    thresholds: List[float],
    test_size: float = _DEFAULT_TEST_SIZE,
) -> Dict[float, _SpamMetrics]:
    """{threshold: {"precision": [...], "recall": [...], "fpr": [...],
    "abstain": [...]}}, one value per seed in `seeds` -- see the module
    docstring for why is_spam can be handed to TfidfClassifier/select_c as
    the label list in place of category.
    """
    results: Dict[float, _SpamMetrics] = {
        threshold: {"precision": [], "recall": [], "fpr": [], "abstain": []}
        for threshold in thresholds
    }
    for seed in seeds:
        train_rows, test_rows = stratified_split(rows, test_size=test_size, seed=seed)
        train_texts = [row["text"] for row in train_rows]
        train_labels = [row["is_spam"] for row in train_rows]
        test_texts = [row["text"] for row in test_rows]
        test_labels = [row["is_spam"] for row in test_rows]

        c = _select_tfidf_c(
            train_texts, train_labels, _C_SELECTION_CONFIDENCE_THRESHOLD
        )
        for threshold in thresholds:
            precision, recall, fpr, abstain = _spam_metrics_at_threshold(
                train_texts, train_labels, test_texts, test_labels, c, threshold
            )
            results[threshold]["precision"].append(precision)
            results[threshold]["recall"].append(recall)
            results[threshold]["fpr"].append(fpr)
            results[threshold]["abstain"].append(abstain)
    return results


def sweep_category_thresholds(
    rows: List[Dict[str, str]],
    seeds: List[int],
    thresholds: List[float],
    test_size: float = _DEFAULT_TEST_SIZE,
) -> Dict[float, _CategoryMetrics]:
    """{threshold: {"macro_precision": [...], "macro_recall": [...],
    "macro_f1": [...], "abstain": [...]}}, one value per seed in `seeds`.
    Spam rows ("-" category) are excluded first, same as
    scripts/compare_classifiers.py.
    """
    non_spam_rows = [row for row in rows if row["is_spam"] != "1"]
    results: Dict[float, _CategoryMetrics] = {
        threshold: {
            "macro_precision": [],
            "macro_recall": [],
            "macro_f1": [],
            "abstain": [],
        }
        for threshold in thresholds
    }
    for seed in seeds:
        train_rows, test_rows = stratified_split(
            non_spam_rows, test_size=test_size, seed=seed
        )
        train_texts = [row["text"] for row in train_rows]
        train_categories = [row["category"] for row in train_rows]
        test_texts = [row["text"] for row in test_rows]
        test_categories = [row["category"] for row in test_rows]

        c = _select_tfidf_c(
            train_texts, train_categories, _C_SELECTION_CONFIDENCE_THRESHOLD
        )
        for threshold in thresholds:
            precision, recall, f1, abstain = _multiclass_metrics_at_threshold(
                train_texts, train_categories, test_texts, test_categories, c, threshold
            )
            results[threshold]["macro_precision"].append(precision)
            results[threshold]["macro_recall"].append(recall)
            results[threshold]["macro_f1"].append(f1)
            results[threshold]["abstain"].append(abstain)
    return results


def sweep_urgency_thresholds(
    rows: List[Dict[str, str]],
    seeds: List[int],
    thresholds: List[float],
    test_size: float = _DEFAULT_TEST_SIZE,
) -> Dict[float, _CategoryMetrics]:
    """{threshold: {"macro_precision": [...], "macro_recall": [...],
    "macro_f1": [...], "abstain": [...]}}, one value per seed in `seeds`.

    For priority scoring (issue #20 PR 6): urgency is treated as a fourth
    TfidfClassifier use (after category, spam), predicting the "2"/"3"/"4"/
    "5" urgency label directly rather than a continuous score -- classified,
    not regressed, because default_priority in data/categories.json is
    already drawn from that same small fixed set, not a continuous scale a
    regression model would be fitting against.

    Spam rows are excluded, same as the category sweep: their urgency
    column is a placeholder ("1", never a real class among "2"-"5"), not a
    genuine label -- see data/labeled_requests.csv, where every is_spam=1
    row carries urgency=1 alongside category="-". Reusing the exact
    is_spam != "1" exclusion the category sweep already uses, rather than
    filtering on urgency == "1" directly, keeps both sweeps' exclusion
    reasoning the same ("spam rows carry no real label for this column"),
    not coincidentally the same filter for two different reasons.
    """
    non_spam_rows = [row for row in rows if row["is_spam"] != "1"]
    results: Dict[float, _CategoryMetrics] = {
        threshold: {
            "macro_precision": [],
            "macro_recall": [],
            "macro_f1": [],
            "abstain": [],
        }
        for threshold in thresholds
    }
    for seed in seeds:
        train_rows, test_rows = stratified_split(
            non_spam_rows, test_size=test_size, seed=seed
        )
        train_texts = [row["text"] for row in train_rows]
        train_urgencies = [row["urgency"] for row in train_rows]
        test_texts = [row["text"] for row in test_rows]
        test_urgencies = [row["urgency"] for row in test_rows]

        c = _select_tfidf_c(
            train_texts, train_urgencies, _C_SELECTION_CONFIDENCE_THRESHOLD
        )
        for threshold in thresholds:
            precision, recall, f1, abstain = _multiclass_metrics_at_threshold(
                train_texts, train_urgencies, test_texts, test_urgencies, c, threshold
            )
            results[threshold]["macro_precision"].append(precision)
            results[threshold]["macro_recall"].append(recall)
            results[threshold]["macro_f1"].append(f1)
            results[threshold]["abstain"].append(abstain)
    return results


def _print_metric_row(threshold: float, columns: List[Tuple[float, float]]) -> None:
    cells = "".join(f"  {mean:6.3f} ± {std:5.3f}  " for mean, std in columns)
    print(f"{threshold:>5.2f} |{cells}")


def print_spam_report(
    results: Dict[float, _SpamMetrics], thresholds: List[float]
) -> None:
    print("Spam threshold sweep (binary is_spam, TfidfClassifier)")
    header = f"{'thr':>5} |{'precision':^17}|{'recall':^17}|{'FPR (spam)':^17}|{'abstain-rate':^17}"
    print(header)
    print("-" * len(header))
    for threshold in thresholds:
        metrics = results[threshold]
        _print_metric_row(
            threshold,
            [
                _mean_and_std(metrics["precision"]),
                _mean_and_std(metrics["recall"]),
                _mean_and_std(metrics["fpr"]),
                _mean_and_std(metrics["abstain"]),
            ],
        )


def _print_multiclass_report(
    title: str, results: Dict[float, _CategoryMetrics], thresholds: List[float]
) -> None:
    """Shared by category and urgency -- both sweeps produce the exact same
    {"macro_precision"/"macro_recall"/"macro_f1"/"abstain"} shape (see
    _multiclass_metrics_at_threshold), so the report is the same table with
    a different title, not two near-identical copies of the same print
    loop.
    """
    print(f"\n{title}")
    header = f"{'thr':>5} |{'macro-F1':^17}|{'macro-P':^17}|{'macro-R':^17}|{'abstain-rate':^17}"
    print(header)
    print("-" * len(header))
    for threshold in thresholds:
        metrics = results[threshold]
        _print_metric_row(
            threshold,
            [
                _mean_and_std(metrics["macro_f1"]),
                _mean_and_std(metrics["macro_precision"]),
                _mean_and_std(metrics["macro_recall"]),
                _mean_and_std(metrics["abstain"]),
            ],
        )


def print_category_report(
    results: Dict[float, _CategoryMetrics], thresholds: List[float]
) -> None:
    _print_multiclass_report(
        "Category threshold sweep (7-class, TfidfClassifier)", results, thresholds
    )


def print_urgency_report(
    results: Dict[float, _CategoryMetrics], thresholds: List[float]
) -> None:
    _print_multiclass_report(
        "Urgency threshold sweep (4-class, TfidfClassifier)", results, thresholds
    )


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=_DEFAULT_INPUT)
    parser.add_argument("--seeds", type=int, nargs="+", default=_DEFAULT_SEEDS)
    parser.add_argument(
        "--spam-thresholds", type=float, nargs="+", default=_DEFAULT_SPAM_THRESHOLDS
    )
    parser.add_argument(
        "--category-thresholds",
        type=float,
        nargs="+",
        default=_DEFAULT_CATEGORY_THRESHOLDS,
    )
    parser.add_argument(
        "--urgency-thresholds",
        type=float,
        nargs="+",
        default=_DEFAULT_URGENCY_THRESHOLDS,
    )
    parser.add_argument("--test-size", type=float, default=_DEFAULT_TEST_SIZE)
    parser.add_argument(
        "--skip-spam",
        action="store_true",
        help="Skip the spam sweep, run the others.",
    )
    parser.add_argument(
        "--skip-category",
        action="store_true",
        help="Skip the category sweep, run the others.",
    )
    parser.add_argument(
        "--skip-urgency",
        action="store_true",
        help="Skip the urgency sweep, run the others.",
    )
    args = parser.parse_args(argv)

    rows = _load_rows(args.input)
    print(f"seeds={args.seeds}\n")

    if not args.skip_spam:
        spam_results = sweep_spam_thresholds(
            rows, args.seeds, args.spam_thresholds, args.test_size
        )
        print_spam_report(spam_results, args.spam_thresholds)

    if not args.skip_category:
        category_results = sweep_category_thresholds(
            rows, args.seeds, args.category_thresholds, args.test_size
        )
        print_category_report(category_results, args.category_thresholds)

    if not args.skip_urgency:
        urgency_results = sweep_urgency_thresholds(
            rows, args.seeds, args.urgency_thresholds, args.test_size
        )
        print_urgency_report(urgency_results, args.urgency_thresholds)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
