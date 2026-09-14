"""Stratified train/validation(/test) split, shared by
scripts/split_labeled_requests.py (the train/test split for the labeled
request dataset) and src/services/tfidf_classifier.py's select_c (which
carves its own validation split out of whatever training data it is given).

Preserves each stratum's class balance in both halves rather than splitting
uniformly at random, which matters on a dataset this small: a handful of
categories only have a dozen or so rows, and a plain random split can
easily starve one of them from the smaller half entirely.
"""

import random
from typing import Dict, List, Tuple

_DEFAULT_TEST_SIZE = 0.2
_DEFAULT_SEED = 42


def _stratum_key(row: Dict[str, str]) -> str:
    """`is_spam=1` rows all carry category="-", so they are stratified on
    is_spam instead of the (shared, meaningless) category value.
    """
    return "spam" if row["is_spam"] == "1" else row["category"]


def stratified_split(
    rows: List[Dict[str, str]],
    test_size: float = _DEFAULT_TEST_SIZE,
    seed: int = _DEFAULT_SEED,
) -> Tuple[List[Dict[str, str]], List[Dict[str, str]]]:
    """Split rows into (train, test), preserving each stratum's class balance.

    Deterministic for a given (rows, test_size, seed): strata are visited in
    a fixed (sorted) order and shuffled with a seeded RNG, so re-running with
    the same inputs reproduces the same split. A stratum with only one row
    goes entirely to train -- there is no way to put a row in both halves.
    """
    strata: Dict[str, List[Dict[str, str]]] = {}
    for row in rows:
        strata.setdefault(_stratum_key(row), []).append(row)

    rng = random.Random(seed)
    train: List[Dict[str, str]] = []
    test: List[Dict[str, str]] = []
    for key in sorted(strata):
        stratum_rows = list(strata[key])
        rng.shuffle(stratum_rows)
        test_count = (
            max(1, round(len(stratum_rows) * test_size)) if len(stratum_rows) > 1 else 0
        )
        test.extend(stratum_rows[:test_count])
        train.extend(stratum_rows[test_count:])
    return train, test
