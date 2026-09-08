"""Tests for src/services/rule_based_classifier.py."""

from src.services.rule_based_classifier import RuleBasedClassifier


def test_obvious_pothole_complaint_is_classified_as_altyapi():
    classifier = RuleBasedClassifier()

    prediction = classifier.predict(
        "Sokağımızdaki yol çukuru çok tehlikeli, araçlar zarar görüyor."
    )

    assert prediction == "Altyapı"


def test_unrelated_text_abstains():
    classifier = RuleBasedClassifier()

    prediction = classifier.predict(
        "Belediye başkanına teşekkür etmek istiyorum, harika bir hizmet."
    )

    assert prediction is None


def test_predict_all_matches_predict_per_text():
    classifier = RuleBasedClassifier()
    texts = [
        "Sokağımızdaki yol çukuru çok tehlikeli.",
        "Belediye başkanına teşekkür etmek istiyorum.",
    ]

    predictions = classifier.predict_all(texts)

    assert predictions == [classifier.predict(text) for text in texts]
