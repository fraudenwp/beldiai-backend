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
never exercised by a plain `python -m scripts.compare_classifiers` run. When
included, its actual token usage (from LLMClassifier.usage_summary()) is
reported alongside the comparison table: average input/output tokens per
request and an estimated dollar cost, priced at Haiku's per-token rate by
default (--llm-input-price-per-million / --llm-output-price-per-million
override this for a different model).

--multi-seed is a separate, free-only mode: instead of the single
train/test split above, it re-splits data/labeled_requests.csv with several
different seeds (via stratified_split, same as split_labeled_requests.py)
and scores RuleBased/TFIDF on each, reporting per-seed macro-F1/abstention
plus their mean +/- std. A single split can be a lucky or unlucky draw on a
dataset this small; this mode is how to tell that apart from a result that
holds up across several splits. LLMClassifier is not part of this mode --
repeating it across several seeds would multiply its API cost for the same
question --multi-seed exists to answer for free.

--hard-examples is a third mode: instead of scoring against ground truth, it
runs RuleBased and TFIDF (trained on --train, same as the default mode) --
and LLM too if --include-llm is also passed -- over
data/hard_examples.csv's realistic, deliberately messy, unlabeled requests
(mixed topics in one sentence, vague phrasing, slang/typos/abbreviations, an
out-of-taxonomy request) and prints each classifier's prediction for each
example side by side. There is no accuracy here to measure -- these examples
were picked precisely because there is no single obviously-correct category
for several of them -- the point is watching how each classifier actually
behaves on real-world phrasing, not the clean, single-topic style of the
labeled dataset.
"""

import argparse
import csv
import statistics
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from scripts.split_labeled_requests import stratified_split
from src.services.llm_classifier import LLMClassifier, LLMUsage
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

# Haiku's per-token rate (src/services/llm_classifier.py's default model),
# used to estimate --include-llm's cost. Override
# --llm-input/output-price-per-million if ANTHROPIC_CLASSIFIER_MODEL points
# at a different model.
_HAIKU_INPUT_PRICE_PER_MILLION = 1.00
_HAIKU_OUTPUT_PRICE_PER_MILLION = 5.00

# Candidates for TfidfClassifier's C, picked by _select_tfidf_c on a
# validation split -- see the module docstring.
_TFIDF_C_CANDIDATES: List[float] = [1, 5, 10, 30, 100]
_VALIDATION_SIZE = 0.2
_VALIDATION_SEED = 42

# --multi-seed defaults: the full (pre-split) dataset, and enough distinct
# seeds to distinguish a fluke split from a consistent result without
# re-fitting TFIDF (and its C search) so many times the mode gets slow.
_DEFAULT_MULTI_SEED_INPUT = Path("data/labeled_requests.csv")
_DEFAULT_MULTI_SEED_SEEDS: List[int] = [1, 2, 3, 4, 5]
_DEFAULT_MULTI_SEED_TEST_SIZE = 0.2  # matches split_labeled_requests.py's default

_DEFAULT_HARD_EXAMPLES_INPUT = Path("data/hard_examples.csv")

_COLUMN_WIDTH = 6
_SUPPORT_WIDTH = 5
_METRIC_HEADERS = ["P", "R", "F1", "Ab"]


def _non_spam_texts_and_categories(
    rows: List[Dict[str, str]],
) -> Tuple[List[str], List[str]]:
    """(texts, categories) for the non-spam rows of a labeled_requests-shaped
    row list -- see the module docstring for why spam rows are excluded.
    """
    texts: List[str] = []
    categories: List[str] = []
    for row in rows:
        if row["is_spam"] == "1":
            continue
        texts.append(row["text"])
        categories.append(row["category"])
    return texts, categories


def _load_labeled_rows(path: Path) -> Tuple[List[str], List[str]]:
    """(texts, categories) for the non-spam rows of a
    labeled_requests-shaped CSV file.
    """
    with path.open(newline="", encoding="utf-8") as csv_file:
        rows = list(csv.DictReader(csv_file))
    return _non_spam_texts_and_categories(rows)


def _load_hard_example_texts(path: Path) -> List[str]:
    """The `text` column of a hard-examples CSV -- see the module
    docstring's --hard-examples section. Unlike _load_labeled_rows, there is
    no category/is_spam column to read: these examples have no ground truth
    by design.
    """
    with path.open(newline="", encoding="utf-8") as csv_file:
        return [row["text"] for row in csv.DictReader(csv_file)]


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


@dataclass(frozen=True)
class SeedResult:
    """One classifier's overall macro-F1 and abstention rate on one seed's
    stratified train/test split of the full dataset -- what
    _print_multi_seed_summary aggregates across seeds into a mean +/- std.
    """

    seed: int
    macro_f1: float
    abstention_rate: float


def _multi_seed_results(
    rows: List[Dict[str, str]],
    seeds: List[int],
    test_size: float,
    tfidf_confidence_threshold: float,
) -> Dict[str, List[SeedResult]]:
    """RuleBased and TFIDF's macro-F1 / abstention rate on a fresh stratified
    split of `rows` for each seed in `seeds` -- see the module docstring's
    --multi-seed section for why this matters more than a single split's
    numbers. TfidfClassifier is refit (including re-selecting `C` via
    _select_tfidf_c) for every seed, since a different split changes its
    training data too; RuleBasedClassifier needs no training and is simply
    re-scored on each seed's test half.
    """
    results: Dict[str, List[SeedResult]] = {"RuleBased": [], "TFIDF": []}
    for seed in seeds:
        train_rows, test_rows = stratified_split(rows, test_size=test_size, seed=seed)
        train_texts, train_categories = _non_spam_texts_and_categories(train_rows)
        test_texts, test_categories = _non_spam_texts_and_categories(test_rows)

        rule_based_predictions = RuleBasedClassifier().predict_all(test_texts)
        results["RuleBased"].append(
            SeedResult(
                seed=seed,
                macro_f1=_macro_f1(
                    RequestClassificationEvaluator.evaluate(
                        test_categories, rule_based_predictions
                    )
                ),
                abstention_rate=RequestClassificationEvaluator.abstention_rate(
                    rule_based_predictions
                ),
            )
        )

        tfidf_c = _select_tfidf_c(
            train_texts, train_categories, tfidf_confidence_threshold
        )
        tfidf_predictions = (
            TfidfClassifier(confidence_threshold=tfidf_confidence_threshold, C=tfidf_c)
            .fit(train_texts, train_categories)
            .predict_all(test_texts)
        )
        results["TFIDF"].append(
            SeedResult(
                seed=seed,
                macro_f1=_macro_f1(
                    RequestClassificationEvaluator.evaluate(
                        test_categories, tfidf_predictions
                    )
                ),
                abstention_rate=RequestClassificationEvaluator.abstention_rate(
                    tfidf_predictions
                ),
            )
        )
    return results


def _mean_and_std(values: List[float]) -> Tuple[float, float]:
    if not values:
        return 0.0, 0.0
    return statistics.mean(values), statistics.pstdev(values)


def _print_multi_seed_summary(results: Dict[str, List[SeedResult]]) -> None:
    for name, seed_results in results.items():
        print(f"\n{name} ({len(seed_results)} seeds)")
        print("  seed   macro-F1   abstention")
        for result in seed_results:
            print(
                f"  {result.seed:>4}   {result.macro_f1:>8.2f}   "
                f"{result.abstention_rate:>10.2f}"
            )
        f1_mean, f1_std = _mean_and_std([result.macro_f1 for result in seed_results])
        ab_mean, ab_std = _mean_and_std(
            [result.abstention_rate for result in seed_results]
        )
        print(
            f"  mean ± std: macro-F1 {f1_mean:.2f} ± {f1_std:.2f}, "
            f"abstention {ab_mean:.2f} ± {ab_std:.2f}"
        )


def _print_llm_usage(
    usage: LLMUsage, input_price_per_million: float, output_price_per_million: float
) -> None:
    if usage.request_count == 0:
        print("\nLLM usage: no requests were made.")
        return
    avg_input_tokens = usage.input_tokens / usage.request_count
    avg_output_tokens = usage.output_tokens / usage.request_count
    estimated_cost = (
        usage.input_tokens / 1_000_000 * input_price_per_million
        + usage.output_tokens / 1_000_000 * output_price_per_million
    )
    print(
        f"\nLLM usage: {usage.request_count} requests, "
        f"avg {avg_input_tokens:.0f} input / {avg_output_tokens:.0f} output "
        f"tokens per request ({usage.input_tokens} input / "
        f"{usage.output_tokens} output tokens total), "
        f"estimated cost ${estimated_cost:.4f} "
        f"(at ${input_price_per_million:.2f}/1M input, "
        f"${output_price_per_million:.2f}/1M output tokens)."
    )


def _print_hard_examples(
    texts: List[str], predictions: List[Tuple[str, List[Optional[str]]]]
) -> None:
    """Each hard example, followed by every classifier's prediction for it --
    see the module docstring's --hard-examples section for why there is no
    accuracy to report here, only predictions to eyeball side by side.
    """
    for index, text in enumerate(texts):
        print(f"{index + 1}. {text}")
        for name, classifier_predictions in predictions:
            prediction = classifier_predictions[index]
            print(f"   {name}: {prediction if prediction is not None else '(abstain)'}")
        print()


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
    parser.add_argument(
        "--llm-input-price-per-million",
        type=float,
        default=_HAIKU_INPUT_PRICE_PER_MILLION,
        help=(
            "USD per 1M input tokens, for --include-llm's estimated cost "
            "line. Defaults to Haiku's rate -- override if "
            "ANTHROPIC_CLASSIFIER_MODEL points at a different model."
        ),
    )
    parser.add_argument(
        "--llm-output-price-per-million",
        type=float,
        default=_HAIKU_OUTPUT_PRICE_PER_MILLION,
        help="USD per 1M output tokens, for --include-llm's estimated cost line.",
    )
    parser.add_argument(
        "--multi-seed",
        action="store_true",
        help=(
            "Instead of the single --train/--test split, re-split "
            "--multi-seed-input with several different seeds and score "
            "RuleBased/TFIDF on each -- free, no LLM calls. Reports each "
            "seed's macro-F1/abstention plus their mean +/- std, to tell a "
            "consistent result apart from a single lucky/unlucky split."
        ),
    )
    parser.add_argument(
        "--multi-seed-input", type=Path, default=_DEFAULT_MULTI_SEED_INPUT
    )
    parser.add_argument(
        "--multi-seed-seeds",
        type=int,
        nargs="+",
        default=_DEFAULT_MULTI_SEED_SEEDS,
    )
    parser.add_argument(
        "--multi-seed-test-size", type=float, default=_DEFAULT_MULTI_SEED_TEST_SIZE
    )
    parser.add_argument(
        "--hard-examples",
        action="store_true",
        help=(
            "Instead of scoring against ground truth, run RuleBased/TFIDF "
            "(and LLM if --include-llm is also passed) on "
            "--hard-examples-input's realistic, unlabeled hard examples and "
            "print each classifier's prediction side by side. No accuracy "
            "is measured -- there is no ground truth for these on purpose."
        ),
    )
    parser.add_argument(
        "--hard-examples-input", type=Path, default=_DEFAULT_HARD_EXAMPLES_INPUT
    )
    args = parser.parse_args(argv)

    if args.multi_seed:
        with args.multi_seed_input.open(newline="", encoding="utf-8") as csv_file:
            rows = list(csv.DictReader(csv_file))
        results = _multi_seed_results(
            rows,
            args.multi_seed_seeds,
            args.multi_seed_test_size,
            args.tfidf_confidence_threshold,
        )
        _print_multi_seed_summary(results)
        return 0

    if args.hard_examples:
        hard_example_texts = _load_hard_example_texts(args.hard_examples_input)
        train_texts, train_categories = _load_labeled_rows(args.train)

        tfidf_c = _select_tfidf_c(
            train_texts, train_categories, args.tfidf_confidence_threshold
        )
        tfidf_classifier = TfidfClassifier(
            confidence_threshold=args.tfidf_confidence_threshold, C=tfidf_c
        ).fit(train_texts, train_categories)

        hard_example_predictions: List[Tuple[str, List[Optional[str]]]] = [
            ("RuleBased", RuleBasedClassifier().predict_all(hard_example_texts)),
            ("TFIDF", tfidf_classifier.predict_all(hard_example_texts)),
        ]

        hard_example_llm_usage: Optional[LLMUsage] = None
        if args.include_llm:
            llm_classifier = LLMClassifier(
                confidence_threshold=args.llm_confidence_threshold
            )
            hard_example_predictions.append(
                ("LLM", llm_classifier.predict_all(hard_example_texts))
            )
            hard_example_llm_usage = llm_classifier.usage_summary()

        _print_hard_examples(hard_example_texts, hard_example_predictions)
        if hard_example_llm_usage is not None:
            _print_llm_usage(
                hard_example_llm_usage,
                args.llm_input_price_per_million,
                args.llm_output_price_per_million,
            )
        return 0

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

    llm_usage: Optional[LLMUsage] = None
    if args.include_llm:
        llm_classifier = LLMClassifier(
            confidence_threshold=args.llm_confidence_threshold
        )
        llm_predictions = llm_classifier.predict_all(test_texts)
        llm_usage = llm_classifier.usage_summary()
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
    if llm_usage is not None:
        _print_llm_usage(
            llm_usage,
            args.llm_input_price_per_million,
            args.llm_output_price_per_million,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
