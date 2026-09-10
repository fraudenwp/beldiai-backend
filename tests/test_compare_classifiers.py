"""Tests for scripts/compare_classifiers.py.

The main thing worth proving here is that _select_tfidf_c -- which tunes
TfidfClassifier's C on a validation split carved out of the training set --
never trains on anything beyond the train data it was given. Scoring `C`
against the same data the final comparison is later reported on would make
that comparison's numbers meaningless, which is exactly the mistake this
function exists to avoid (see its docstring and scripts/compare_classifiers.py's
module docstring).
"""

from typing import Dict, List, Tuple

import pytest

from scripts.compare_classifiers import (
    _load_labeled_rows,
    _macro_f1,
    _mean_and_std,
    _multi_seed_results,
    _select_tfidf_c,
)
from src.services.request_classification import ClassMetrics
from src.services.tfidf_classifier import TfidfClassifier


def _fake_train_set() -> Tuple[List[str], List[str]]:
    texts = [f"train sample {i}" for i in range(20)]
    categories = ["A"] * 5 + ["B"] * 5 + ["C"] * 5 + ["D"] * 5
    return texts, categories


def _fake_full_dataset_rows() -> List[Dict[str, str]]:
    """A full (pre-split) labeled_requests-shaped dataset for
    _multi_seed_results: enough rows per category that every seed's
    stratified split lands some in both train and test.
    """
    rows: List[Dict[str, str]] = []
    for category in ["A", "B", "C", "D"]:
        rows.extend(
            {"text": f"{category} sample {i}", "category": category, "is_spam": "0"}
            for i in range(10)
        )
    return rows


def test_select_tfidf_c_only_trains_on_data_derived_from_the_given_train_set(
    monkeypatch,
):
    train_texts, train_categories = _fake_train_set()
    # Stands in for a separate, never-passed-in test set: if any fit() call
    # below ever sees one of these, _select_tfidf_c reached outside the
    # train data it was actually given.
    forbidden_texts = {f"test sample {i}" for i in range(10)}

    fit_calls: List[Tuple[List[str], List[str]]] = []
    original_fit = TfidfClassifier.fit

    def spy_fit(self, texts, categories):
        fit_calls.append((list(texts), list(categories)))
        return original_fit(self, texts, categories)

    monkeypatch.setattr(TfidfClassifier, "fit", spy_fit)

    selected_c = _select_tfidf_c(
        train_texts, train_categories, confidence_threshold=0.5, candidates=[1, 10]
    )

    assert selected_c in (1, 10)
    assert len(fit_calls) == 2  # one fit per candidate C, no extra work
    for texts, categories in fit_calls:
        assert not (set(texts) & forbidden_texts)
        assert set(texts) <= set(train_texts)
        assert len(texts) == len(categories)
        # A held-out validation split actually happened: fit() is never
        # handed the entire given train set, only a sub-train part of it.
        assert 0 < len(texts) < len(train_texts)


def test_select_tfidf_c_is_deterministic():
    train_texts, train_categories = _fake_train_set()

    first = _select_tfidf_c(train_texts, train_categories, confidence_threshold=0.5)
    second = _select_tfidf_c(train_texts, train_categories, confidence_threshold=0.5)

    assert first == second


def test_load_labeled_rows_excludes_spam(tmp_path):
    csv_path = tmp_path / "labeled.csv"
    csv_path.write_text(
        "text,category,sub_category,department,urgency,is_spam\n"
        "Yol çukuru var.,Altyapı,Yol çukuru,Fen İşleri Müdürlüğü,3,0\n"
        "Reklam mesajı.,-,-,-,1,1\n"
        "Çöp toplanmıyor.,Temizlik,Çöp alınmıyor,Temizlik İşleri Müdürlüğü,2,0\n",
        encoding="utf-8",
    )

    texts, categories = _load_labeled_rows(csv_path)

    assert texts == ["Yol çukuru var.", "Çöp toplanmıyor."]
    assert categories == ["Altyapı", "Temizlik"]


def test_macro_f1_averages_across_categories():
    metrics = {
        "A": ClassMetrics(precision=1.0, recall=1.0, f1=1.0, support=2, abstained=0),
        "B": ClassMetrics(precision=0.0, recall=0.0, f1=0.0, support=2, abstained=0),
    }

    assert _macro_f1(metrics) == pytest.approx(0.5)


def test_macro_f1_is_zero_for_empty_metrics():
    assert _macro_f1({}) == 0.0


def test_mean_and_std_of_empty_list_is_zero():
    assert _mean_and_std([]) == (0.0, 0.0)


def test_mean_and_std_computes_population_statistics():
    mean, std = _mean_and_std([0.5, 0.7, 0.6])

    assert mean == pytest.approx(0.6)
    assert std == pytest.approx(0.08164965809)


def test_multi_seed_results_is_deterministic_for_the_same_seeds():
    rows = _fake_full_dataset_rows()

    first = _multi_seed_results(
        rows, seeds=[1, 2, 3], test_size=0.2, tfidf_confidence_threshold=0.5
    )
    second = _multi_seed_results(
        rows, seeds=[1, 2, 3], test_size=0.2, tfidf_confidence_threshold=0.5
    )

    assert first == second


def test_multi_seed_results_has_one_entry_per_seed_for_each_classifier():
    rows = _fake_full_dataset_rows()
    seeds = [1, 2, 3, 4]

    results = _multi_seed_results(
        rows, seeds=seeds, test_size=0.2, tfidf_confidence_threshold=0.5
    )

    assert set(results.keys()) == {"RuleBased", "TFIDF"}
    for seed_results in results.values():
        assert [result.seed for result in seed_results] == seeds
