"""Integration tests: real classifier output through RequestClassificationEvaluator.

Isolated tests already cover RuleBasedClassifier.predict()/predict_all() and
TfidfClassifier.predict()/predict_all() on their own (see
test_rule_based_classifier.py, test_tfidf_classifier.py), and
RequestClassificationEvaluator on hand-written y_true/y_pred lists (see
test_request_classification.py). None of them prove the two sides agree with
each other: that a real classifier's `None` means to the evaluator what
RequestClassificationEvaluator.evaluate()'s docstring promises -- landing in
ClassMetrics.abstained rather than in recall/f1's false negatives, and
rolling up correctly into abstention_rate(). That is what these tests check,
by feeding actual predict_all() output into the evaluator instead of a
hand-written y_pred list.
"""

import pytest

from src.services.request_classification import RequestClassificationEvaluator
from src.services.rule_based_classifier import RuleBasedClassifier
from src.services.tfidf_classifier import TfidfClassifier


def _tfidf_training_data():
    texts = [
        "kırmızı elma çok lezzetli",
        "kırmızı elma satın aldım",
        "elma ağacı meyve verdi",
        "kırmızı elma taze",
        "mavi araba hızlı gidiyor",
        "mavi araba yarış yaptı",
        "araba lastik değişti",
        "mavi araba park etti",
        "yeşil çim biçildi",
        "yeşil çim sulandı",
        "çim alanı düzenlendi",
        "yeşil çim taze",
    ]
    categories = ["A"] * 4 + ["B"] * 4 + ["C"] * 4
    return texts, categories


def test_rule_based_predictions_flow_correctly_into_the_evaluator():
    # The second text is deliberately labeled "Altyapı" even though it has
    # nothing to do with it -- RuleBasedClassifier abstains on it (also
    # covered on its own in test_rule_based_classifier.py). Labeling it
    # "Altyapı" anyway is what lets this test see what the evaluator does
    # with that abstain *for a category that also has a real hit*: if the
    # abstain were wrongly folded into false negatives, Altyapı's recall
    # would drop to 0.5 instead of staying at 1.0.
    texts = [
        "Sokağımızdaki yol çukuru çok tehlikeli, araçlar zarar görüyor.",
        "Belediye başkanına teşekkür etmek istiyorum, harika bir hizmet.",
    ]
    true_categories = ["Altyapı", "Altyapı"]

    predictions = RuleBasedClassifier().predict_all(texts)
    assert predictions == ["Altyapı", None]

    metrics = RequestClassificationEvaluator.evaluate(true_categories, predictions)
    altyapi = metrics["Altyapı"]

    assert altyapi.support == 2
    assert altyapi.abstained == 1
    assert altyapi.precision == 1.0
    assert altyapi.recall == 1.0
    assert altyapi.f1 == 1.0
    assert RequestClassificationEvaluator.abstention_rate(predictions) == pytest.approx(
        0.5
    )


def test_tfidf_predictions_flow_correctly_into_the_evaluator():
    train_texts, train_categories = _tfidf_training_data()
    classifier = TfidfClassifier().fit(train_texts, train_categories)

    # Same trick as the rule-based test above: the unrelated text is
    # labeled "A" on purpose so the abstain and a real hit land in the same
    # category's metrics.
    query_texts = ["kırmızı elma çok tatlı", "felsefe kitabı okumayı seviyorum"]
    true_categories = ["A", "A"]

    predictions = classifier.predict_all(query_texts)
    assert predictions == ["A", None]

    metrics = RequestClassificationEvaluator.evaluate(true_categories, predictions)
    a_metrics = metrics["A"]

    assert a_metrics.support == 2
    assert a_metrics.abstained == 1
    assert a_metrics.precision == 1.0
    assert a_metrics.recall == 1.0
    assert a_metrics.f1 == 1.0
    assert RequestClassificationEvaluator.abstention_rate(predictions) == pytest.approx(
        0.5
    )


def test_two_classifiers_scored_on_the_same_inputs_keep_independent_results():
    """Mirrors what scripts/compare_classifiers.py does: the same inputs
    through two different classifiers, each scored on its own by the
    evaluator. Guards against the two classifiers' predictions or metrics
    accidentally bleeding into each other.
    """
    train_texts, train_categories = _tfidf_training_data()
    tfidf = TfidfClassifier().fit(train_texts, train_categories)
    rule_based = RuleBasedClassifier()

    # Each text is in-vocabulary for exactly one of the two classifiers
    # (verified directly: tfidf abstains on the sidewalk complaint, sharing
    # no token at all with the fruit/car/grass training vocabulary above --
    # unlike a pothole sentence sharing "çok", which clears the 0.4
    # confidence threshold instead of abstaining; rule_based abstains on the
    # fruit sentence, having no keyword overlap with any category) -- so
    # their predictions, and therefore their abstention_rate, should differ.
    texts = [
        "kırmızı elma çok tatlı",
        "Kaldırım kırığı yüzünden yürüyemiyoruz, tehlikeli bir durum var.",
    ]
    true_categories = ["A", "Altyapı"]

    tfidf_predictions = tfidf.predict_all(texts)
    rule_based_predictions = rule_based.predict_all(texts)

    assert tfidf_predictions == ["A", None]
    assert rule_based_predictions == [None, "Altyapı"]

    assert RequestClassificationEvaluator.abstention_rate(
        tfidf_predictions
    ) == pytest.approx(0.5)
    assert RequestClassificationEvaluator.abstention_rate(
        rule_based_predictions
    ) == pytest.approx(0.5)

    tfidf_metrics = RequestClassificationEvaluator.evaluate(
        true_categories, tfidf_predictions
    )
    rule_based_metrics = RequestClassificationEvaluator.evaluate(
        true_categories, rule_based_predictions
    )

    assert tfidf_metrics["A"].abstained == 0
    assert tfidf_metrics["Altyapı"].abstained == 1
    assert rule_based_metrics["A"].abstained == 1
    assert rule_based_metrics["Altyapı"].abstained == 0
