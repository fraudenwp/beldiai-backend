"""Measurement-only sweep for issue #20's "is_suspicious" band: which lower
bound, paired with the spam TfidfClassifier's existing 0.8 confidence
threshold (see src/services/hybrid_classification.py's
_SPAM_CONFIDENCE_THRESHOLD), carves out a band of P(spam) that actually
holds genuinely ambiguous rows -- a mix of real spam and real non-spam --
rather than a band that happens to be pure one way or the other (which would
mean the band is miscalibrated, not "suspicious").

Usage:

    python -m scripts.measure_suspicious_band

Methodology, reused directly from scripts/select_confidence_thresholds.py
(issue #20 PR 5) rather than reimplemented:

  - Same dataset (data/labeled_requests.csv), same stratified_split, same
    10-seed list (_DEFAULT_SEEDS) -- a single split is too small a sample on
    this dataset (21-40 spam rows) to trust; every number below is a mean +/-
    population std over repeated splits, not one split's result.
  - Same select_c hyperparameter search, anchored to the same fixed
    confidence_threshold (0.5) select_confidence_thresholds.py uses for it --
    C selection must not depend on the thing being swept (here, the band's
    lower bound), or a change to the lower bound could silently change which
    C gets picked, confounding the comparison.

What is different from select_confidence_thresholds.py's own spam sweep:
that script only measures precision/recall/FPR of the *argmax* decision at
various thresholds. This script instead looks at the *raw* P(spam)
TfidfClassifier assigns each test row (via probabilities_for_label_all,
see _spam_probabilities below) and asks, for each candidate lower bound in
[lower, 0.8): how many rows in that band are truly spam (is_spam=1) vs.
truly not (is_spam=0)? A band that is genuinely "suspicious" should catch a
mix of both -- if a candidate lower bound only ever catches one side, it is
not identifying ambiguity, just moving the existing 0.8 cut point earlier
(or catching nothing at all).

No Anthropic/LLM involvement: TfidfClassifier only, fit entirely from
data/labeled_requests.csv, same as select_confidence_thresholds.py.
"""

import argparse
import csv
import statistics
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from src.services.tfidf_classifier import TfidfClassifier
from src.services.tfidf_classifier import select_c as _select_tfidf_c
from src.utils.stratified_split import stratified_split

_DEFAULT_INPUT = Path("data/labeled_requests.csv")
# Same 10 seeds as scripts/select_confidence_thresholds.py, for the same
# reason: enough distinct seeds to distinguish a fluke split from a
# consistent result on a dataset this small.
_DEFAULT_SEEDS: List[int] = [1, 2, 3, 4, 5, 42, 100, 7, 13, 2024]
_DEFAULT_TEST_SIZE = 0.2

# The existing production spam cutoff (hybrid_classification.py's
# _SPAM_CONFIDENCE_THRESHOLD) -- the band's fixed upper edge. A row at or
# above this is already confidently spam, not "suspicious".
_UPPER_BOUND = 0.8
_DEFAULT_LOWER_BOUNDS: List[float] = [0.4, 0.5, 0.6]

# Same reasoning as select_confidence_thresholds.py's
# _C_SELECTION_CONFIDENCE_THRESHOLD: fixed regardless of which lower bound is
# being swept, so a change to the lower bound can never silently change
# which C select_c picks.
_C_SELECTION_CONFIDENCE_THRESHOLD = 0.5

_SPAM_LABEL = "1"

# {lower_bound: {"band_size": [...], "true_spam_rate": [...],
#  "true_not_spam_rate": [...]}}, one value per seed.
_BandMetrics = Dict[str, List[float]]


def _load_rows(path: Path) -> List[Dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as csv_file:
        return list(csv.DictReader(csv_file))


def _spam_probabilities(classifier: TfidfClassifier, texts: List[str]) -> List[float]:
    """P(spam) for each text -- TfidfClassifier.probabilities_for_label_all,
    not predict_with_confidence_all: the latter only ever reports the *top*
    class's probability, which below the 0.8 cutoff is usually "not spam"
    winning the argmax, making the band this script measures invisible
    through that API (see that method's own docstring; added for exactly
    this need, issue #20's is_suspicious band).
    """
    return classifier.probabilities_for_label_all(texts, _SPAM_LABEL)


def sweep_suspicious_band(
    rows: List[Dict[str, str]],
    seeds: List[int],
    lower_bounds: List[float],
    upper_bound: float = _UPPER_BOUND,
    test_size: float = _DEFAULT_TEST_SIZE,
) -> Dict[float, _BandMetrics]:
    results: Dict[float, _BandMetrics] = {
        lower: {"band_size": [], "true_spam_rate": [], "true_not_spam_rate": []}
        for lower in lower_bounds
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
        # confidence_threshold value here is irrelevant to this script (it
        # only ever affects predict()/predict_all()'s abstain cutoff, never
        # the raw predict_proba this script reads directly) -- fit once per
        # seed, not once per lower bound.
        classifier = TfidfClassifier(C=c).fit(train_texts, train_labels)
        spam_probabilities = _spam_probabilities(classifier, test_texts)

        for lower in lower_bounds:
            in_band_labels = [
                label
                for label, probability in zip(test_labels, spam_probabilities)
                if lower <= probability < upper_bound
            ]
            band_size = len(in_band_labels)
            results[lower]["band_size"].append(float(band_size))
            if band_size:
                true_spam = sum(1 for label in in_band_labels if label == _SPAM_LABEL)
                results[lower]["true_spam_rate"].append(true_spam / band_size)
                results[lower]["true_not_spam_rate"].append(
                    (band_size - true_spam) / band_size
                )
            # A seed with an empty band contributes to band_size's mean/std
            # (as 0) but is excluded from the rate columns -- rates are
            # undefined for an empty band, not 0/0.
    return results


def _mean_and_std(values: List[float]) -> Tuple[float, float]:
    if not values:
        return 0.0, 0.0
    if len(values) == 1:
        return values[0], 0.0
    return statistics.mean(values), statistics.pstdev(values)


def print_band_report(
    results: Dict[float, _BandMetrics], lower_bounds: List[float], upper_bound: float
) -> None:
    print(
        f"\nSuspicious-band sweep ([lower, {upper_bound:.2f}) of raw P(spam), TfidfClassifier)"
    )
    header = (
        f"{'band':>12} |{'band size':^17}|{'true-spam rate':^17}"
        f"|{'true-not-spam rate':^17}|{'seeds w/ data':^15}"
    )
    print(header)
    print("-" * len(header))
    for lower in lower_bounds:
        metrics = results[lower]
        size_mean, size_std = _mean_and_std(metrics["band_size"])
        spam_mean, spam_std = _mean_and_std(metrics["true_spam_rate"])
        not_spam_mean, not_spam_std = _mean_and_std(metrics["true_not_spam_rate"])
        seeds_with_data = len(metrics["true_spam_rate"])
        band_label = f"[{lower:.2f}, {upper_bound:.2f})"
        print(
            f"{band_label:>12} |"
            f"  {size_mean:6.2f} ± {size_std:5.2f}  |"
            f"  {spam_mean:6.3f} ± {spam_std:5.3f}  |"
            f"  {not_spam_mean:6.3f} ± {not_spam_std:5.3f}  |"
            f"  {seeds_with_data:>3}/{len(metrics['band_size']):<3}   "
        )


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=_DEFAULT_INPUT)
    parser.add_argument("--seeds", type=int, nargs="+", default=_DEFAULT_SEEDS)
    parser.add_argument(
        "--lower-bounds", type=float, nargs="+", default=_DEFAULT_LOWER_BOUNDS
    )
    parser.add_argument("--upper-bound", type=float, default=_UPPER_BOUND)
    parser.add_argument("--test-size", type=float, default=_DEFAULT_TEST_SIZE)
    args = parser.parse_args(argv)

    rows = _load_rows(args.input)
    print(f"seeds={args.seeds}")
    print(f"rows={len(rows)}")

    results = sweep_suspicious_band(
        rows, args.seeds, args.lower_bounds, args.upper_bound, args.test_size
    )
    print_band_report(results, args.lower_bounds, args.upper_bound)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
