"""Tests for src/services/request_classification.py."""

import pytest

from src.services.request_classification import RequestClassificationEvaluator


def test_perfect_predictions_score_one_for_every_category():
    y_true = ["Altyapı", "Altyapı", "Temizlik", "Ulaşım"]
    y_pred = ["Altyapı", "Altyapı", "Temizlik", "Ulaşım"]

    metrics = RequestClassificationEvaluator.evaluate(y_true, y_pred)

    assert set(metrics) == {"Altyapı", "Temizlik", "Ulaşım"}
    for category_metrics in metrics.values():
        assert category_metrics.precision == 1.0
        assert category_metrics.recall == 1.0
        assert category_metrics.f1 == 1.0
        # No abstain-behavior regression: with no None predictions, every
        # category's abstained count stays at the old implicit 0.
        assert category_metrics.abstained == 0


def test_metrics_are_computed_independently_per_category():
    # "Temizlik" is never predicted (recall 0), "Ulaşım" is over-predicted
    # (one false positive drags its precision below 1).
    y_true = ["Altyapı", "Temizlik", "Ulaşım", "Ulaşım"]
    y_pred = ["Altyapı", "Ulaşım", "Ulaşım", "Ulaşım"]

    metrics = RequestClassificationEvaluator.evaluate(y_true, y_pred)

    assert metrics["Altyapı"].precision == 1.0
    assert metrics["Altyapı"].recall == 1.0

    assert metrics["Temizlik"].support == 1
    assert metrics["Temizlik"].recall == 0.0

    assert metrics["Ulaşım"].support == 2
    assert metrics["Ulaşım"].precision == pytest.approx(2 / 3)
    assert metrics["Ulaşım"].recall == 1.0


def test_category_only_ever_predicted_gets_zero_support():
    y_true = ["Altyapı", "Altyapı"]
    y_pred = ["Altyapı", "Temizlik"]

    metrics = RequestClassificationEvaluator.evaluate(y_true, y_pred)

    assert metrics["Temizlik"].support == 0
    assert metrics["Temizlik"].precision == 0.0


def test_mismatched_lengths_raise():
    with pytest.raises(ValueError):
        RequestClassificationEvaluator.evaluate(["Altyapı"], ["Altyapı", "Temizlik"])


def test_abstained_sample_is_not_counted_as_a_false_negative():
    # Of the three "Altyapı" samples: one is a hit, one abstains, one is a
    # wrong guess. Only the wrong guess should hurt recall.
    y_true = ["Altyapı", "Altyapı", "Altyapı"]
    y_pred = ["Altyapı", None, "Temizlik"]

    metrics = RequestClassificationEvaluator.evaluate(y_true, y_pred)

    altyapi = metrics["Altyapı"]
    assert altyapi.support == 3
    assert altyapi.abstained == 1
    # recall = tp / (tp + fn) = 1 / (1 + 1), the abstained sample excluded
    # from fn -- counting it would instead give 1/3.
    assert altyapi.recall == pytest.approx(0.5)


def test_abstained_category_never_appears_as_a_predicted_key():
    y_true = ["Altyapı"]
    y_pred = [None]

    metrics = RequestClassificationEvaluator.evaluate(y_true, y_pred)

    assert None not in metrics
    assert metrics["Altyapı"].abstained == 1
    assert metrics["Altyapı"].recall == 0.0


def test_abstention_rate_is_the_share_of_none_predictions():
    y_pred = ["Altyapı", None, "Temizlik", None]

    assert RequestClassificationEvaluator.abstention_rate(y_pred) == pytest.approx(0.5)


def test_abstention_rate_is_zero_with_no_predictions():
    assert RequestClassificationEvaluator.abstention_rate([]) == 0.0


def test_abstention_rate_is_zero_when_nothing_abstains():
    y_pred = ["Altyapı", "Temizlik"]

    assert RequestClassificationEvaluator.abstention_rate(y_pred) == 0.0
