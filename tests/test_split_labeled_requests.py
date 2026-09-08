"""Tests for the labeled-request train/test split (scripts/split_labeled_requests.py)."""

from typing import Dict, List

from scripts.split_labeled_requests import _stratum_key, stratified_split


def _row(category: str, index: int, is_spam: str = "0") -> Dict[str, str]:
    return {
        "text": f"example {index} for {category}",
        "category": category,
        "sub_category": "-",
        "department": "-",
        "urgency": "1",
        "is_spam": is_spam,
    }


def _sample_rows() -> List[Dict[str, str]]:
    """12 rows per real category (enough for a stratified split to land at
    least one in test), plus a spam bucket that all shares category="-".
    """
    rows: List[Dict[str, str]] = []
    for category in ["Altyapı", "Temizlik", "Ulaşım"]:
        rows.extend(_row(category, i) for i in range(12))
    rows.extend(_row("-", i, is_spam="1") for i in range(12))
    return rows


def test_split_is_deterministic_for_the_same_seed():
    rows = _sample_rows()

    train_a, test_a = stratified_split(rows, seed=42)
    train_b, test_b = stratified_split(rows, seed=42)

    assert train_a == train_b
    assert test_a == test_b


def test_split_differs_for_a_different_seed():
    rows = _sample_rows()

    _, test_seed_1 = stratified_split(rows, seed=1)
    _, test_seed_2 = stratified_split(rows, seed=2)

    assert test_seed_1 != test_seed_2


def test_every_stratum_has_at_least_one_row_in_test():
    rows = _sample_rows()

    _, test = stratified_split(rows, seed=42)

    strata_in_input = {_stratum_key(row) for row in rows}
    strata_in_test = {_stratum_key(row) for row in test}
    assert strata_in_test == strata_in_input


def test_every_row_ends_up_in_exactly_one_side():
    rows = _sample_rows()

    train, test = stratified_split(rows, seed=42)
    train_keys = {tuple(row.items()) for row in train}
    test_keys = {tuple(row.items()) for row in test}

    assert len(train) + len(test) == len(rows)
    assert not (train_keys & test_keys)


def test_spam_rows_are_stratified_separately_from_category_dash():
    """is_spam=1 rows and any (hypothetical) non-spam category="-" row must
    not be pooled into the same stratum, since they mean different things.
    """
    rows = [_row("-", i, is_spam="1") for i in range(10)]
    rows.extend(_row("-", i, is_spam="0") for i in range(10))

    _, test = stratified_split(rows, seed=42)

    for row in test:
        if row["is_spam"] == "1":
            assert _stratum_key(row) == "spam"
        else:
            assert _stratum_key(row) == "-"
