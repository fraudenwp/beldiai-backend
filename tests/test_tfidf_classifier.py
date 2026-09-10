"""Tests for src/services/tfidf_classifier.py."""

from typing import List, Tuple

import pytest

from src.services.tfidf_classifier import TfidfClassifier


def _training_data() -> Tuple[List[str], List[str]]:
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


def test_predict_before_fit_raises():
    classifier = TfidfClassifier()

    with pytest.raises(RuntimeError):
        classifier.predict("kırmızı elma")


def test_obvious_example_is_classified_correctly():
    texts, categories = _training_data()
    classifier = TfidfClassifier().fit(texts, categories)

    assert classifier.predict("kırmızı elma çok tatlı") == "A"


def test_unrelated_text_abstains_below_confidence_threshold():
    texts, categories = _training_data()
    classifier = TfidfClassifier().fit(texts, categories)

    # Shares no vocabulary at all with the training texts (unlike, say, a
    # sentence built from ordinary Turkish verbs like "yaptı" or "etti",
    # several of which do appear in training rows above) -- TF-IDF maps it
    # to an all-zero feature vector, so the model has nothing to go on.
    prediction = classifier.predict("felsefe kitabı okumayı seviyorum")

    assert prediction is None


def test_predict_all_matches_predict_per_text():
    texts, categories = _training_data()
    classifier = TfidfClassifier().fit(texts, categories)
    queries = ["kırmızı elma çok tatlı", "mavi araba hızlı"]

    predictions = classifier.predict_all(queries)

    assert predictions == [classifier.predict(query) for query in queries]
