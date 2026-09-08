"""Stratified train/test split for the labeled request dataset.

Usage (inside the web container):

    python -m scripts.split_labeled_requests

Splits data/labeled_requests.csv into data/labeled_requests_train.csv and
data/labeled_requests_test.csv, keeping each stratum's class balance intact
in both files. `is_spam=1` rows all share category="-", so stratifying on
category alone would pool every spam row into one meaningless bucket
together with any other row a future dataset gives category="-"; spam rows
are stratified on is_spam instead, everything else on category. The split is
deterministic (fixed random seed by default) so re-running it against the
same input reproduces the same train/test rows.
"""

import argparse
import csv
import random
from pathlib import Path
from typing import Dict, List, Optional, Tuple

_DEFAULT_INPUT = Path("data/labeled_requests.csv")
_DEFAULT_TRAIN_OUTPUT = Path("data/labeled_requests_train.csv")
_DEFAULT_TEST_OUTPUT = Path("data/labeled_requests_test.csv")
_DEFAULT_TEST_SIZE = 0.2
_DEFAULT_SEED = 42


def _stratum_key(row: Dict[str, str]) -> str:
    """Spam rows all carry category="-", so they are stratified on is_spam
    instead of the (shared, meaningless) category value.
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


def _read_rows(path: Path) -> Tuple[List[str], List[Dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as csv_file:
        reader = csv.DictReader(csv_file)
        return list(reader.fieldnames or []), list(reader)


def _write_rows(path: Path, fieldnames: List[str], rows: List[Dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=_DEFAULT_INPUT)
    parser.add_argument("--train-output", type=Path, default=_DEFAULT_TRAIN_OUTPUT)
    parser.add_argument("--test-output", type=Path, default=_DEFAULT_TEST_OUTPUT)
    parser.add_argument("--test-size", type=float, default=_DEFAULT_TEST_SIZE)
    parser.add_argument("--seed", type=int, default=_DEFAULT_SEED)
    args = parser.parse_args(argv)

    fieldnames, rows = _read_rows(args.input)
    train, test = stratified_split(rows, test_size=args.test_size, seed=args.seed)
    _write_rows(args.train_output, fieldnames, train)
    _write_rows(args.test_output, fieldnames, test)
    print(f"train: {len(train)} rows -> {args.train_output}")
    print(f"test: {len(test)} rows -> {args.test_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
