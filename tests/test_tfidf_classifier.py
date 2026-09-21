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


def test_predict_with_confidence_matches_predict_when_accepted():
    texts, categories = _training_data()
    classifier = TfidfClassifier().fit(texts, categories)

    category, confidence = classifier.predict_with_confidence("kırmızı elma çok tatlı")

    assert category == "A"
    assert confidence >= classifier._confidence_threshold


def test_predict_with_confidence_reports_confidence_even_when_abstaining():
    # category follows predict()'s abstain contract (None here), but
    # confidence is still the model's actual top probability -- a caller
    # auditing *why* this abstained isn't left with no signal at all.
    texts, categories = _training_data()
    classifier = TfidfClassifier().fit(texts, categories)

    category, confidence = classifier.predict_with_confidence(
        "felsefe kitabı okumayı seviyorum"
    )

    assert category is None
    assert confidence < classifier._confidence_threshold
    assert confidence > 0.0


def test_predict_with_confidence_all_matches_predict_with_confidence_per_text():
    texts, categories = _training_data()
    classifier = TfidfClassifier().fit(texts, categories)
    queries = ["kırmızı elma çok tatlı", "mavi araba hızlı"]

    results = classifier.predict_with_confidence_all(queries)

    assert results == [classifier.predict_with_confidence(query) for query in queries]


# ---------------------------------------------------------------------------
# probability_for_label / probabilities_for_label_all: unlike
# predict_with_confidence(_all), which only ever reports the *winning*
# class's probability, these report one named class's raw probability
# regardless of whether it wins the argmax -- added for
# HybridClassificationService's is_suspicious band (issue #20 PR 6), which
# needs P(spam) even when "not spam" wins.
# ---------------------------------------------------------------------------


def _binary_training_data() -> Tuple[List[str], List[str]]:
    texts = [
        "bedava iphone kazandin hemen tikla",
        "kredi karti bilgilerinizi güncelleyin link",
        "tebrikler cekilisi kazandiniz",
        "sinirsiz internet paketi hediye",
        "yol çukuru var araçlar zarar görüyor",
        "sokak lambası bozuk akşam karanlık",
        "çöp konteyneri boşaltılmıyor günlerdir",
        "parktaki salıncak kırılmış tehlikeli",
    ]
    labels = ["1"] * 4 + ["0"] * 4
    return texts, labels


def test_probability_for_label_before_fit_raises():
    classifier = TfidfClassifier()

    with pytest.raises(RuntimeError):
        classifier.probability_for_label("bir metin", "1")


def test_probability_for_label_matches_confidence_when_it_is_the_argmax():
    texts, labels = _binary_training_data()
    classifier = TfidfClassifier().fit(texts, labels)

    category, confidence = classifier.predict_with_confidence(
        "bedava hediye kazandiniz hemen tikla"
    )
    spam_probability = classifier.probability_for_label(
        "bedava hediye kazandiniz hemen tikla", "1"
    )

    assert category == "1"
    assert spam_probability == pytest.approx(confidence)


def test_probability_for_label_reports_the_losing_class_too():
    # predict_with_confidence only ever reports whichever class wins the
    # argmax -- when "0" wins, P("1") is not retrievable through it at all,
    # which is exactly the gap this method exists to close.
    texts, labels = _binary_training_data()
    classifier = TfidfClassifier().fit(texts, labels)
    text = "yol çukuru var araçlar zarar görüyor tehlikeli"

    category, confidence = classifier.predict_with_confidence(text)
    spam_probability = classifier.probability_for_label(text, "1")

    assert category == "0"
    assert spam_probability == pytest.approx(1 - confidence)
    assert spam_probability < 0.5


def test_probabilities_for_label_all_matches_probability_for_label_per_text():
    texts, labels = _binary_training_data()
    classifier = TfidfClassifier().fit(texts, labels)
    queries = ["bedava hediye kazandiniz", "yol çukuru var"]

    results = classifier.probabilities_for_label_all(queries, "1")

    assert results == [
        pytest.approx(classifier.probability_for_label(query, "1"))
        for query in queries
    ]


def test_probabilities_for_label_all_empty_texts_returns_empty_list():
    texts, labels = _binary_training_data()
    classifier = TfidfClassifier().fit(texts, labels)

    assert classifier.probabilities_for_label_all([], "1") == []


def test_probability_for_label_unknown_label_raises():
    texts, labels = _binary_training_data()
    classifier = TfidfClassifier().fit(texts, labels)

    with pytest.raises(ValueError):
        classifier.probability_for_label("bir metin", "unknown-label")
