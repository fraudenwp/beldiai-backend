"""The labeled request dataset and its fixed train/test split.

The one place that knows where the labeled dataset lives and how it is
split, so the production classifier and scripts/split_labeled_requests.py
cannot drift apart on either -- the same kind of drift that once left
production fitting TF-IDF with a different `C` than the comparison script
had validated (see src/services/tfidf_classifier.py).

Production must not depend on data/labeled_requests_train.csv existing: the
script generates that file and it is deliberately gitignored, so a fresh
clone -- and any image built from one -- does not have it. split_rows()
recomputes the same split in memory from the committed source file instead.
The split is deterministic for a fixed seed, so the result is row-for-row
what the script writes to disk.
"""

import csv
from pathlib import Path
from typing import Dict, List, Tuple

from src.utils.stratified_split import stratified_split

LABELED_REQUESTS_PATH = Path("data/labeled_requests.csv")
TEST_SIZE = 0.2
SEED = 42


def split_rows(
    path: Path = LABELED_REQUESTS_PATH,
) -> Tuple[List[Dict[str, str]], List[Dict[str, str]]]:
    """(train, test) rows of the labeled dataset, split exactly as
    scripts/split_labeled_requests.py splits it by default."""
    with path.open(newline="", encoding="utf-8") as csv_file:
        rows = list(csv.DictReader(csv_file))
    return stratified_split(rows, test_size=TEST_SIZE, seed=SEED)
