"""Tests for src/services/priority_scoring.py.

The urgency classifier is faked out (no TF-IDF fitting) -- these tests are
about score_priority's own blending logic (the ±1 clip, the abstain-means-
base-priority fallback, the priority_score formula), not the classifier's
own behavior (covered in test_tfidf_classifier.py). _get_urgency_classifier
itself (the singleton/select_c wiring) is covered separately, mirroring
test_hybrid_classification.py's own singleton test for
_get_tfidf_classifier/_get_spam_classifier.
"""

from typing import Optional, Tuple

import pytest

from src.services import priority_scoring
from src.services.priority_scoring import (
    _clip_to_base_plus_minus_one,
    predict_urgency,
    score_priority,
)

# Captured before any test/fixture can monkeypatch the module attribute --
# see test_hybrid_classification.py's identical pattern and comment for why
# a direct reference to the real function is needed for the singleton test.
_real_get_urgency_classifier = priority_scoring._get_urgency_classifier


class _FakeUrgencyClassifier:
    def __init__(self, label: Optional[str], confidence: float) -> None:
        self._label = label
        self._confidence = confidence
        self.calls = []

    def predict_with_confidence(self, text: str) -> Tuple[Optional[str], float]:
        self.calls.append(text)
        return self._label, self._confidence


def _install_fake_urgency(monkeypatch, label: Optional[str], confidence: float):
    fake = _FakeUrgencyClassifier(label, confidence)
    monkeypatch.setattr(priority_scoring, "_get_urgency_classifier", lambda: fake)
    return fake


# ---------------------------------------------------------------------------
# _clip_to_base_plus_minus_one: pure arithmetic, independent of whether the
# real classifier could ever actually produce these inputs.
# ---------------------------------------------------------------------------


def test_clip_leaves_prediction_unchanged_within_one_of_base():
    assert _clip_to_base_plus_minus_one(base=3, predicted=3) == 3
    assert _clip_to_base_plus_minus_one(base=3, predicted=4) == 4
    assert _clip_to_base_plus_minus_one(base=3, predicted=2) == 2


def test_clip_caps_a_far_above_prediction_at_base_plus_one():
    # base=2, predicted "5" -- the example from the design discussion:
    # capped at 3, never allowed to reach 5.
    assert _clip_to_base_plus_minus_one(base=2, predicted=5) == 3


def test_clip_caps_a_far_below_prediction_at_base_minus_one():
    assert _clip_to_base_plus_minus_one(base=4, predicted=2) == 3


def test_clip_can_reach_base_minus_one_down_to_level_one():
    # Level 1 is unreachable through the real urgency classifier (its own
    # label floor is "2", so a base of 2 has nothing lower to clip toward --
    # see the module docstring), but the clip function itself has no
    # awareness of that domain and must still get the arithmetic right at
    # its lower bound: base=2, a (hypothetically) confident predicted=1
    # clips to base-1=1, not 0 or some other value.
    assert _clip_to_base_plus_minus_one(base=2, predicted=1) == 1


def test_clip_never_moves_by_more_than_one_regardless_of_distance():
    assert _clip_to_base_plus_minus_one(base=5, predicted=1) == 4
    assert _clip_to_base_plus_minus_one(base=1, predicted=9) == 2


# ---------------------------------------------------------------------------
# predict_urgency: label string -> int conversion, abstain -> None.
# ---------------------------------------------------------------------------


def test_predict_urgency_converts_the_label_to_int(monkeypatch):
    _install_fake_urgency(monkeypatch, "4", 0.75)

    level, confidence = predict_urgency("bir talep metni")

    assert level == 4
    assert isinstance(level, int)
    assert confidence == pytest.approx(0.75)


def test_predict_urgency_abstain_returns_none_level_with_real_confidence(monkeypatch):
    _install_fake_urgency(monkeypatch, None, 0.3)

    level, confidence = predict_urgency("belirsiz bir metin")

    assert level is None
    assert confidence == pytest.approx(0.3)


# ---------------------------------------------------------------------------
# score_priority: the full blend.
# ---------------------------------------------------------------------------


def test_score_priority_uses_base_directly_on_abstain(monkeypatch):
    _install_fake_urgency(monkeypatch, None, 0.2)

    result = score_priority("bir talep metni", base_priority=3)

    assert result.base_priority == 3
    assert result.predicted_urgency is None
    assert result.confidence == pytest.approx(0.2)
    assert result.final_priority == 3
    assert result.priority_score == pytest.approx(60.0)


def test_score_priority_applies_clip_when_confident_above_base(monkeypatch):
    _install_fake_urgency(monkeypatch, "5", 0.9)

    result = score_priority("acil bir talep", base_priority=2)

    assert result.predicted_urgency == 5
    assert result.final_priority == 3  # base + 1, not 5
    assert result.priority_score == pytest.approx(60.0)


def test_score_priority_applies_clip_when_confident_below_base(monkeypatch):
    _install_fake_urgency(monkeypatch, "2", 0.85)

    result = score_priority("az onemli bir talep", base_priority=4)

    assert result.predicted_urgency == 2
    assert result.final_priority == 3  # base - 1, not 2
    assert result.priority_score == pytest.approx(60.0)


def test_score_priority_lower_bound_reaches_level_one_and_priority_twenty(
    monkeypatch,
):
    # Directly requested edge case: base=2 with a confident low prediction.
    # Faked here (see the module docstring for why the real classifier can
    # never actually produce a "1" or a prediction below its own "2" floor)
    # to prove score_priority's own arithmetic handles the boundary
    # correctly, independent of whether this input is reachable in
    # production.
    _install_fake_urgency(monkeypatch, "1", 0.95)

    result = score_priority("cok az onemli", base_priority=2)

    assert result.final_priority == 1
    assert result.priority_score == pytest.approx(20.0)


def test_score_priority_matches_base_when_prediction_equals_base(monkeypatch):
    _install_fake_urgency(monkeypatch, "3", 0.99)

    result = score_priority("orta onemli bir talep", base_priority=3)

    assert result.final_priority == 3
    assert result.priority_score == pytest.approx(60.0)


@pytest.mark.parametrize(
    "level,expected_score",
    [(1, 20.0), (2, 40.0), (3, 60.0), (4, 80.0), (5, 100.0)],
)
def test_priority_score_property_is_level_times_twenty(
    monkeypatch, level, expected_score
):
    _install_fake_urgency(monkeypatch, str(level), 0.99)

    result = score_priority("bir talep", base_priority=level)

    assert result.final_priority == level
    assert result.priority_score == pytest.approx(expected_score)


# ---------------------------------------------------------------------------
# _get_urgency_classifier: independent singleton, mirrors
# test_hybrid_classification.py's own tests for _get_tfidf_classifier and
# _get_spam_classifier.
# ---------------------------------------------------------------------------


def test_get_urgency_classifier_selects_c_via_validation_instead_of_the_default(
    monkeypatch,
):
    priority_scoring._urgency_classifier = None
    priority_scoring._urgency_selected_c = None
    try:
        texts = [f"train sample {i}" for i in range(20)]
        urgencies = ["2"] * 10 + ["4"] * 10
        monkeypatch.setattr(
            priority_scoring,
            "_load_urgency_training_rows",
            lambda: (texts, urgencies),
        )
        monkeypatch.setattr(priority_scoring, "_select_tfidf_c", lambda t, c: 42.0)

        classifier = _real_get_urgency_classifier()

        assert priority_scoring._urgency_selected_c == 42.0
        assert classifier._model.C == 42.0
        assert classifier._confidence_threshold == (
            priority_scoring._URGENCY_CONFIDENCE_THRESHOLD
        )

        # Cached: a second call must not re-select or re-fit.
        assert _real_get_urgency_classifier() is classifier
    finally:
        priority_scoring._urgency_classifier = None
        priority_scoring._urgency_selected_c = None


def test_load_urgency_training_rows_excludes_spam():
    # Real data/labeled_requests.csv -- spam rows carry urgency="1" as a
    # placeholder, never a genuine level; must not leak into training.
    texts, urgencies = priority_scoring._load_urgency_training_rows()

    assert texts and len(texts) == len(urgencies)
    assert "1" not in urgencies
    assert set(urgencies) <= {"2", "3", "4", "5"}
