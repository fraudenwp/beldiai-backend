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

The splitting logic itself (`stratified_split`/`_stratum_key`) lives in
src/utils/stratified_split.py, not here -- src/services/tfidf_classifier.py's
select_c also needs it (to carve its own validation split out of training
data), and src/ can't depend on scripts/. Re-exported here so this stays the
one CLI entrypoint for producing the train/test files on disk, and so
existing imports of `scripts.split_labeled_requests.stratified_split` keep
working.
"""

import argparse
import csv
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from src.services.labeled_requests import LABELED_REQUESTS_PATH, SEED, TEST_SIZE
from src.utils.stratified_split import _stratum_key, stratified_split

# Input, test size and seed come from src/services/labeled_requests.py, which
# production uses to recompute this same split in memory. Change them there,
# not here, or the files this writes stop matching what the classifier trains on.
_DEFAULT_INPUT = LABELED_REQUESTS_PATH
_DEFAULT_TRAIN_OUTPUT = Path("data/labeled_requests_train.csv")
_DEFAULT_TEST_OUTPUT = Path("data/labeled_requests_test.csv")
_DEFAULT_TEST_SIZE = TEST_SIZE
_DEFAULT_SEED = SEED

__all__ = ["_stratum_key", "main", "stratified_split"]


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
