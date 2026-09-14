"""Tests for scripts/select_confidence_thresholds.py.

Focuses on this script's own logic -- TfidfClassifier and
RequestClassificationEvaluator's own correctness are covered in
test_tfidf_classifier.py / test_request_classification.py. What's specific
here: the FPR formula (1 - recall of the "0"/not-spam class), that spam
rows are excluded from the category sweep, and that both sweeps produce one
value per seed per threshold without leaking test data into training.
"""

import csv
from pathlib import Path
from typing import Dict, List

import pytest

from scripts.select_confidence_thresholds import (
    _category_metrics_at_threshold,
    _load_rows,
    _mean_and_std,
    _spam_metrics_at_threshold,
    main,
    sweep_category_thresholds,
    sweep_spam_thresholds,
)
from src.services.request_classification import RequestClassificationEvaluator
from src.services.tfidf_classifier import TfidfClassifier


def _fake_spam_rows() -> List[Dict[str, str]]:
    """10 spam + 10 non-spam rows with disjoint, unambiguous vocabulary, so
    TfidfClassifier separates them cleanly and the sweep's own arithmetic
    (not the classifier's accuracy) is what a wrong assertion would catch.
    """
    rows: List[Dict[str, str]] = []
    for i in range(10):
        rows.append(
            {
                "text": f"asdfgh qwerty zxcvb {i}",
                "category": "-",
                "sub_category": "-",
                "department": "-",
                "urgency": "1",
                "is_spam": "1",
            }
        )
        rows.append(
            {
                "text": f"mahalledeki yol cukuru buyuyor {i}",
                "category": "Altyapı",
                "sub_category": "Yol çukuru",
                "department": "Fen İşleri Müdürlüğü",
                "urgency": "3",
                "is_spam": "0",
            }
        )
    return rows


def _fake_category_rows() -> List[Dict[str, str]]:
    rows: List[Dict[str, str]] = []
    for category, phrase in [
        ("A", "kirmizi elma"),
        ("B", "mavi araba"),
        ("C", "yesil cim"),
    ]:
        for i in range(10):
            rows.append(
                {
                    "text": f"{phrase} ornek {i}",
                    "category": category,
                    "sub_category": "-",
                    "department": "-",
                    "urgency": "2",
                    "is_spam": "0",
                }
            )
    rows.append(
        {
            "text": "asdasdasd",
            "category": "-",
            "sub_category": "-",
            "department": "-",
            "urgency": "1",
            "is_spam": "1",
        }
    )
    return rows


def _fake_full_dataset_rows() -> List[Dict[str, str]]:
    """3 categories x 10 rows plus 10 spam rows -- enough of both for
    main()'s default (spam + category) path to fit and split cleanly,
    unlike _fake_category_rows's single spam row.
    """
    return _fake_category_rows()[:-1] + [
        {
            "text": f"asdfgh qwerty zxcvb {i}",
            "category": "-",
            "sub_category": "-",
            "department": "-",
            "urgency": "1",
            "is_spam": "1",
        }
        for i in range(10)
    ]


def _write_rows(path: Path, rows: List[Dict[str, str]]) -> None:
    fieldnames = [
        "text",
        "category",
        "sub_category",
        "department",
        "urgency",
        "is_spam",
    ]
    with path.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def test_load_rows_reads_every_column(tmp_path):
    csv_path = tmp_path / "labeled.csv"
    csv_path.write_text(
        "text,category,sub_category,department,urgency,is_spam\n"
        "Yol çukuru var.,Altyapı,Yol çukuru,Fen İşleri Müdürlüğü,3,0\n"
        "asdasdasd,-,-,-,1,1\n",
        encoding="utf-8",
    )

    rows = _load_rows(csv_path)

    assert rows == [
        {
            "text": "Yol çukuru var.",
            "category": "Altyapı",
            "sub_category": "Yol çukuru",
            "department": "Fen İşleri Müdürlüğü",
            "urgency": "3",
            "is_spam": "0",
        },
        {
            "text": "asdasdasd",
            "category": "-",
            "sub_category": "-",
            "department": "-",
            "urgency": "1",
            "is_spam": "1",
        },
    ]


def test_mean_and_std_of_empty_list_is_zero():
    assert _mean_and_std([]) == (0.0, 0.0)


def test_mean_and_std_of_single_value_has_zero_std():
    assert _mean_and_std([0.8]) == (0.8, 0.0)


def test_mean_and_std_computes_population_statistics():
    mean, std = _mean_and_std([0.5, 0.7, 0.6])

    assert mean == pytest.approx(0.6)
    assert std == pytest.approx(0.08164965809)


def test_spam_metrics_at_threshold_separates_spam_from_real_text():
    rows = _fake_spam_rows()
    train_rows = rows[:16]
    test_rows = rows[16:]
    train_texts = [row["text"] for row in train_rows]
    train_labels = [row["is_spam"] for row in train_rows]
    test_texts = [row["text"] for row in test_rows]
    test_labels = [row["is_spam"] for row in test_rows]

    precision, recall, fpr, abstain = _spam_metrics_at_threshold(
        train_texts, train_labels, test_texts, test_labels, c=10, threshold=0.5
    )

    # Disjoint vocabulary between the two classes: a mid threshold should
    # classify all of the (small, clean) test set confidently and correctly.
    assert precision == pytest.approx(1.0)
    assert recall == pytest.approx(1.0)
    assert fpr == pytest.approx(0.0)
    assert abstain == pytest.approx(0.0)


def test_spam_metrics_at_threshold_fpr_formula_matches_one_minus_not_spam_recall():
    rows = _fake_spam_rows()
    train_rows = rows[:16]
    test_rows = rows[16:]
    train_texts = [row["text"] for row in train_rows]
    train_labels = [row["is_spam"] for row in train_rows]
    test_texts = [row["text"] for row in test_rows]
    test_labels = [row["is_spam"] for row in test_rows]

    threshold = 0.5
    classifier = TfidfClassifier(confidence_threshold=threshold, C=10).fit(
        train_texts, train_labels
    )
    predictions = classifier.predict_all(test_texts)
    metrics = RequestClassificationEvaluator.evaluate(test_labels, predictions)
    expected_fpr = 1 - metrics["0"].recall

    _precision, _recall, fpr, _abstain = _spam_metrics_at_threshold(
        train_texts, train_labels, test_texts, test_labels, c=10, threshold=threshold
    )

    assert fpr == pytest.approx(expected_fpr)


def test_spam_metrics_at_threshold_handles_missing_not_spam_class():
    # All-spam test set: "0" never appears in y_true, so
    # RequestClassificationEvaluator.evaluate has no "0" entry at all --
    # the fpr formula must not blow up on that.
    train_rows = _fake_spam_rows()[:16]
    train_texts = [row["text"] for row in train_rows]
    train_labels = [row["is_spam"] for row in train_rows]
    test_texts = ["asdfgh qwerty zxcvb 99"]
    test_labels = ["1"]

    _precision, _recall, fpr, _abstain = _spam_metrics_at_threshold(
        train_texts, train_labels, test_texts, test_labels, c=10, threshold=0.5
    )

    assert fpr == 0.0


def test_category_metrics_at_threshold_computes_macro_averages():
    rows = _fake_category_rows()
    non_spam_rows = [row for row in rows if row["is_spam"] != "1"]
    train_rows = non_spam_rows[:24]
    test_rows = non_spam_rows[24:]
    train_texts = [row["text"] for row in train_rows]
    train_categories = [row["category"] for row in train_rows]
    test_texts = [row["text"] for row in test_rows]
    test_categories = [row["category"] for row in test_rows]

    precision, recall, f1, abstain = _category_metrics_at_threshold(
        train_texts, train_categories, test_texts, test_categories, c=10, threshold=0.3
    )

    assert precision == pytest.approx(1.0)
    assert recall == pytest.approx(1.0)
    assert f1 == pytest.approx(1.0)
    assert abstain == pytest.approx(0.0)


def test_sweep_spam_thresholds_has_one_value_per_seed_per_threshold():
    rows = _fake_spam_rows()
    seeds = [1, 2, 3]
    thresholds = [0.5, 0.8]

    results = sweep_spam_thresholds(rows, seeds, thresholds, test_size=0.3)

    assert set(results.keys()) == set(thresholds)
    for threshold in thresholds:
        for metric in ("precision", "recall", "fpr", "abstain"):
            assert len(results[threshold][metric]) == len(seeds)


def test_sweep_spam_thresholds_is_deterministic():
    rows = _fake_spam_rows()

    first = sweep_spam_thresholds(rows, seeds=[1, 2], thresholds=[0.5], test_size=0.3)
    second = sweep_spam_thresholds(rows, seeds=[1, 2], thresholds=[0.5], test_size=0.3)

    assert first == second


def test_sweep_category_thresholds_excludes_spam_rows():
    rows = _fake_category_rows()

    # Would raise (or silently include "-" as a bogus "category") if a spam
    # row ever reached training -- stratified_split's own spam stratum
    # would then need a real category value it doesn't have.
    results = sweep_category_thresholds(
        rows, seeds=[1], thresholds=[0.3], test_size=0.3
    )

    assert results[0.3]["macro_f1"]  # ran without error, produced a result


def test_main_prints_both_sweeps_by_default(tmp_path, capsys):
    rows = _fake_full_dataset_rows()
    csv_path = tmp_path / "labeled.csv"
    _write_rows(csv_path, rows)

    exit_code = main(
        [
            "--input",
            str(csv_path),
            "--seeds",
            "1",
            "2",
            "--spam-thresholds",
            "0.5",
            "--category-thresholds",
            "0.3",
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == 0
    assert "Spam threshold sweep" in captured.out
    assert "Category threshold sweep" in captured.out


def test_main_skip_spam_omits_spam_report(tmp_path, capsys):
    rows = _fake_category_rows()
    csv_path = tmp_path / "labeled.csv"
    _write_rows(csv_path, rows)

    exit_code = main(
        [
            "--input",
            str(csv_path),
            "--seeds",
            "1",
            "--category-thresholds",
            "0.3",
            "--skip-spam",
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == 0
    assert "Spam threshold sweep" not in captured.out
    assert "Category threshold sweep" in captured.out


def test_main_skip_category_omits_category_report(tmp_path, capsys):
    rows = _fake_spam_rows()
    csv_path = tmp_path / "labeled.csv"
    _write_rows(csv_path, rows)

    exit_code = main(
        [
            "--input",
            str(csv_path),
            "--seeds",
            "1",
            "--spam-thresholds",
            "0.5",
            "--skip-category",
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == 0
    assert "Spam threshold sweep" in captured.out
    assert "Category threshold sweep" not in captured.out
