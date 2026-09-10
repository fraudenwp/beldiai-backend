"""Compare the two free request-category classifiers for issue #20.

Usage (inside the web container, after scripts/split_labeled_requests.py has
produced the train/test files it reads by default):

    python -m scripts.compare_classifiers

Trains TfidfClassifier on data/labeled_requests_train.csv, runs both it and
RuleBasedClassifier (which needs no training) over
data/labeled_requests_test.csv, scores each with
RequestClassificationEvaluator, and prints their per-category
support/precision/recall/f1/abstained side by side plus each classifier's
overall abstention rate.

TfidfClassifier's `C` is chosen here, not hardcoded: _select_tfidf_c carves a
validation split out of the training set (via stratified_split, the same
function scripts/split_labeled_requests.py uses) and picks whichever
candidate scores best there. The test set is never touched while choosing
`C` -- tuning a hyperparameter against the same data the final comparison is
reported on would make that comparison's numbers meaningless.

Spam rows (is_spam=1, category="-") are excluded from training, validation
and evaluation: "-" isn't one of data/categories.json's seven categories,
and spam detection is a separate concern this comparison doesn't address.

This script only measures; it does not decide which classifier (if either)
goes to production.

LLMClassifier (src/services/llm_classifier.py) is scored alongside RuleBased
and TFIDF only when --include-llm is passed: every prediction it makes is a
real, billed Anthropic API call, so unlike the two free classifiers it is
never exercised by a plain `python -m scripts.compare_classifiers` run.
"""

import argparse
import csv
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from scripts.split_labeled_requests import stratified_split
from src.services.llm_classifier import LLMClassifier
from src.services.request_classification import (
    ClassMetrics,
    RequestClassificationEvaluator,
)
from src.services.rule_based_classifier import RuleBasedClassifier
from src.services.tfidf_classifier import TfidfClassifier

_DEFAULT_TRAIN = Path("data/labeled_requests_train.csv")
_DEFAULT_TEST = Path("data/labeled_requests_test.csv")
_DEFAULT_TFIDF_CONFIDENCE_THRESHOLD = 0.5
_DEFAULT_LLM_CONFIDENCE_THRESHOLD = 0.7

# Candidates for TfidfClassifier's C, picked by _select_tfidf_c on a
# validation split -- see the module docstring.
_TFIDF_C_CANDIDATES: List[float] = [1, 5, 10, 30, 100]
_VALIDATION_SIZE = 0.2
_VALIDATION_SEED = 42

_COLUMN_WIDTH = 6
_SUPPORT_WIDTH = 5
_METRIC_HEADERS = ["P", "R", "F1", "Ab"]


def _load_labeled_rows(path: Path) -> Tuple[List[str], List[str]]:
    """(texts, categories) for the non-spam rows of a
    labeled_requests-shaped CSV -- see the module docstring for why spam
    rows are excluded.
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


def _macro_f1(metrics: Dict[str, ClassMetrics]) -> float:
    if not metrics:
        return 0.0
    return sum(category_metrics.f1 for category_metrics in metrics.values()) / len(
        metrics
    )


def _select_tfidf_c(
    train_texts: List[str],
    train_categories: List[str],
    confidence_threshold: float,
    candidates: List[float] = _TFIDF_C_CANDIDATES,
) -> float:
    """Pick TfidfClassifier's `C` by macro-F1 on a validation split carved
    out of the training set. The test set plays no part in this -- see the
    module docstring.
    """
    rows = [
        {"text": text, "category": category, "is_spam": "0"}
        for text, category in zip(train_texts, train_categories)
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
        score = _macro_f1(
            RequestClassificationEvaluator.evaluate(validation_categories, predictions)
        )
        if score > best_score:
            best_score = score
            best_c = c
    return best_c


def _metric_cell(metrics: Optional[ClassMetrics]) -> str:
    if metrics is None:
        return "n/a".rjust(_COLUMN_WIDTH) * len(_METRIC_HEADERS)
    values = [metrics.precision, metrics.recall, metrics.f1]
    cell = "".join(f"{value:.2f}".rjust(_COLUMN_WIDTH) for value in values)
    return cell + str(metrics.abstained).rjust(_COLUMN_WIDTH)


def _print_comparison(
    categories: List[str],
    supports: Dict[str, int],
    results: List[Tuple[str, Dict[str, ClassMetrics], float]],
) -> None:
    name_width = max(len(category) for category in [*categories, "Category"])
    block_width = _COLUMN_WIDTH * len(_METRIC_HEADERS)

    header = "Category".ljust(name_width) + " | " + "Sup".rjust(_SUPPORT_WIDTH)
    sub_header = " " * name_width + " | " + " " * _SUPPORT_WIDTH
    for name, _metrics, _rate in results:
        header += " | " + name.center(block_width)
        sub_header += " | " + "".join(h.rjust(_COLUMN_WIDTH) for h in _METRIC_HEADERS)
    print(header)
    print(sub_header)
    print("-" * len(header))

    for category in categories:
        line = (
            category.ljust(name_width)
            + " | "
            + str(supports.get(category, 0)).rjust(_SUPPORT_WIDTH)
        )
        for _name, metrics, _rate in results:
            line += " | " + _metric_cell(metrics.get(category))
        print(line)

    print("-" * len(header))
    footer = "Abstention rate".ljust(name_width) + " | " + " " * _SUPPORT_WIDTH
    for _name, _metrics, rate in results:
        footer += " | " + f"{rate:.2f}".rjust(block_width)
    print(footer)
    print(
        "\nSup = how many test examples actually belong to that category -- a "
        "1.00 built on a support of 1 or 2 is far less trustworthy than one "
        "built on 15+."
    )


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train", type=Path, default=_DEFAULT_TRAIN)
    parser.add_argument("--test", type=Path, default=_DEFAULT_TEST)
    parser.add_argument(
        "--tfidf-confidence-threshold",
        type=float,
        default=_DEFAULT_TFIDF_CONFIDENCE_THRESHOLD,
    )
    parser.add_argument(
        "--include-llm",
        action="store_true",
        help=(
            "Also score LLMClassifier on the test set. Makes one real, "
            "billed Anthropic API call per test example -- run deliberately, "
            "not from CI or a loop."
        ),
    )
    parser.add_argument(
        "--llm-confidence-threshold",
        type=float,
        default=_DEFAULT_LLM_CONFIDENCE_THRESHOLD,
    )
    args = parser.parse_args(argv)

    train_texts, train_categories = _load_labeled_rows(args.train)
    test_texts, test_categories = _load_labeled_rows(args.test)

    rule_based_predictions = RuleBasedClassifier().predict_all(test_texts)

    tfidf_c = _select_tfidf_c(
        train_texts, train_categories, args.tfidf_confidence_threshold
    )
    print(f"TFIDF: selected C={tfidf_c} on a validation split of the training set.\n")
    tfidf_predictions = (
        TfidfClassifier(confidence_threshold=args.tfidf_confidence_threshold, C=tfidf_c)
        .fit(train_texts, train_categories)
        .predict_all(test_texts)
    )

    results = [
        (
            "RuleBased",
            RequestClassificationEvaluator.evaluate(
                test_categories, rule_based_predictions
            ),
            RequestClassificationEvaluator.abstention_rate(rule_based_predictions),
        ),
        (
            "TFIDF",
            RequestClassificationEvaluator.evaluate(test_categories, tfidf_predictions),
            RequestClassificationEvaluator.abstention_rate(tfidf_predictions),
        ),
    ]

    if args.include_llm:
        llm_predictions = LLMClassifier(
            confidence_threshold=args.llm_confidence_threshold
        ).predict_all(test_texts)
        results.append(
            (
                "LLM",
                RequestClassificationEvaluator.evaluate(
                    test_categories, llm_predictions
                ),
                RequestClassificationEvaluator.abstention_rate(llm_predictions),
            )
        )

    categories = sorted(set(test_categories))
    supports = Counter(test_categories)
    _print_comparison(categories, supports, results)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
