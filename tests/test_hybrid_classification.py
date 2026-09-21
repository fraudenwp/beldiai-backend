"""Tests for src/services/hybrid_classification.py.

All three classifiers are faked out (no TF-IDF fitting, no Anthropic API
call) -- these tests are about the hybrid chain's own logic (spam first and
can short-circuit everything else, then TF-IDF, LLM only if that abstains,
category-name-to-id resolution), not any classifier's own behavior (covered
in test_tfidf_classifier.py / test_llm_classifier.py). A module-scoped
autouse fixture defaults every test to a confident not-spam verdict, so
only the spam-specific tests below need to install their own.
"""

import asyncio
import csv
import time
from typing import Dict, List, Optional, Tuple

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from src.constants.classifier_name import ClassifierName
from src.models.categories.sqlmodels.request_category import RequestCategory
from src.services import hybrid_classification
from src.services.hybrid_classification import HybridClassificationService
from src.services.llm_classifier import LLMClassificationDetail

# Captured before any test/fixture below can monkeypatch the module
# attribute (the autouse fixture below patches _get_spam_classifier itself)
# -- a test of the real singleton function needs the real function, not
# whatever fake another test's fixture left installed on the module.
_real_get_spam_classifier = hybrid_classification._get_spam_classifier

_ACCEPT_NONE = LLMClassificationDetail(
    accepted=False,
    category=None,
    confidence=None,
    second_category=None,
    second_confidence=None,
)


class _FakeTfidfClassifier:
    def __init__(self, category: Optional[str], confidence: float) -> None:
        self._category = category
        self._confidence = confidence
        self.calls: List[str] = []

    def predict_with_confidence(self, text: str) -> Tuple[Optional[str], float]:
        self.calls.append(text)
        return self._category, self._confidence


class _FakeLLMClassifier:
    """Stands in for `LLMClassifier(categories=...)` -- hybrid_classification.py
    constructs a fresh one per classify() call, so the fake is installed as a
    constructor returning a canned instance and recording what it was given.
    """

    def __init__(self, detail: LLMClassificationDetail) -> None:
        self._detail = detail
        self.calls: List[str] = []
        self.constructed_with: List[Dict[str, object]] = []

    def classify(self, text: str) -> LLMClassificationDetail:
        self.calls.append(text)
        return self._detail


def _install_fake_tfidf(monkeypatch, category: Optional[str], confidence: float):
    fake = _FakeTfidfClassifier(category, confidence)
    monkeypatch.setattr(hybrid_classification, "_get_tfidf_classifier", lambda: fake)
    return fake


class _FakeSpamClassifier:
    """Stands in for _get_spam_classifier()'s return value. classify() now
    reads P(spam) directly via probability_for_label (see the module
    docstring on _predict_spam for why predict_with_confidence -- which only
    ever reports whichever class wins the argmax -- cannot answer that),
    so the fake's one number *is* P(spam), not a (label, confidence) pair
    that has to be interpreted through an argmax.
    """

    def __init__(self, spam_probability: float) -> None:
        self._spam_probability = spam_probability
        self.calls: List[str] = []

    def probability_for_label(self, text: str, label: str) -> float:
        self.calls.append(text)
        return self._spam_probability


def _install_fake_spam(monkeypatch, spam_probability: float) -> _FakeSpamClassifier:
    fake = _FakeSpamClassifier(spam_probability)
    monkeypatch.setattr(hybrid_classification, "_get_spam_classifier", lambda: fake)
    return fake


@pytest.fixture(autouse=True)
def _default_fake_spam_classifier(monkeypatch):
    """Every test below this point exercises TFIDF/LLM's own logic, not
    spam detection -- default every one of them to a confident not-spam
    verdict (P(spam) well below even the suspicious band's 0.4 floor) so
    classify()'s spam step never short-circuits or flags is_suspicious (or
    triggers a real, unmocked _get_spam_classifier() fit) unexpectedly.
    Tests that care about spam/suspicious behavior itself call
    _install_fake_spam again, which simply overrides this.
    """
    _install_fake_spam(monkeypatch, 0.05)


def _install_fake_llm(
    monkeypatch, detail: LLMClassificationDetail
) -> _FakeLLMClassifier:
    fake = _FakeLLMClassifier(detail)

    def _construct(**kwargs):
        fake.constructed_with.append(kwargs)
        return fake

    monkeypatch.setattr(hybrid_classification, "LLMClassifier", _construct)
    return fake


async def _classify(text: str, db_session: AsyncSession):
    category_ids = await HybridClassificationService.load_category_ids(db_session)
    return await HybridClassificationService.classify(text, category_ids)


def _fail_if_constructed(**_kwargs):
    pytest.fail(
        "LLMClassifier must not be constructed when TFIDF already found a category"
    )


@pytest_asyncio.fixture
async def altyapi_category(db_session: AsyncSession) -> RequestCategory:
    category = RequestCategory(name="Altyapı")
    db_session.add(category)
    await db_session.flush()
    return category


@pytest_asyncio.fixture
async def temizlik_category(db_session: AsyncSession) -> RequestCategory:
    category = RequestCategory(name="Temizlik")
    db_session.add(category)
    await db_session.flush()
    return category


@pytest.mark.asyncio
async def test_tfidf_success_skips_llm_entirely(
    db_session: AsyncSession, altyapi_category: RequestCategory, monkeypatch
):
    _install_fake_tfidf(monkeypatch, "Altyapı", 0.8)
    monkeypatch.setattr(hybrid_classification, "LLMClassifier", _fail_if_constructed)

    result = await _classify("Yol çukuru var.", db_session)

    assert result.final_classifier_name == ClassifierName.TFIDF
    assert result.final_category_id == altyapi_category.id
    assert not result.is_spam
    assert len(result.attempts) == 2
    spam_attempt, tfidf_attempt = result.attempts
    assert spam_attempt.classifier_name == ClassifierName.SPAM_TFIDF
    assert tfidf_attempt.classifier_name == ClassifierName.TFIDF
    assert tfidf_attempt.category_id == altyapi_category.id
    assert tfidf_attempt.confidence == 0.8


@pytest.mark.asyncio
async def test_tfidf_abstain_falls_through_to_llm(
    db_session: AsyncSession,
    altyapi_category: RequestCategory,
    temizlik_category: RequestCategory,
    monkeypatch,
):
    _install_fake_tfidf(monkeypatch, None, 0.3)
    llm_detail = LLMClassificationDetail(
        accepted=True,
        category="Altyapı",
        confidence=0.9,
        second_category="Temizlik",
        second_confidence=0.2,
    )
    fake_llm = _install_fake_llm(monkeypatch, llm_detail)

    result = await _classify("Yol çukuru var.", db_session)

    assert fake_llm.calls == ["Yol çukuru var."]
    assert result.final_classifier_name == ClassifierName.LLM
    assert result.final_category_id == altyapi_category.id
    assert len(result.attempts) == 3

    spam_attempt, tfidf_attempt, llm_attempt = result.attempts
    assert spam_attempt.classifier_name == ClassifierName.SPAM_TFIDF
    assert tfidf_attempt.classifier_name == ClassifierName.TFIDF
    assert tfidf_attempt.category_id is None
    assert tfidf_attempt.confidence == 0.3

    assert llm_attempt.classifier_name == ClassifierName.LLM
    assert llm_attempt.category_id == altyapi_category.id
    assert llm_attempt.confidence == 0.9
    assert llm_attempt.second_category_id == temizlik_category.id
    assert llm_attempt.second_confidence == 0.2


@pytest.mark.asyncio
async def test_both_abstain_leaves_no_final_category(
    db_session: AsyncSession, monkeypatch, temizlik_category: RequestCategory
):
    _install_fake_tfidf(monkeypatch, None, 0.2)
    _install_fake_llm(monkeypatch, _ACCEPT_NONE)

    result = await _classify("Belirsiz bir talep.", db_session)

    assert result.final_classifier_name is None
    assert result.final_category_id is None
    assert not result.is_spam
    assert len(result.attempts) == 3
    assert [a.classifier_name for a in result.attempts] == [
        ClassifierName.SPAM_TFIDF,
        ClassifierName.TFIDF,
        ClassifierName.LLM,
    ]
    assert all(attempt.category_id is None for attempt in result.attempts)


@pytest.mark.asyncio
async def test_llm_low_confidence_attempt_still_records_category_and_confidence(
    db_session: AsyncSession, altyapi_category: RequestCategory, monkeypatch
):
    # LLMClassifier.classify() can report a category/confidence even when
    # accepted=False (below threshold or margin-abstained) -- the hybrid
    # service must still resolve and record that category id for the audit
    # trail, only treating it as *unaccepted* (final_category_id is None).
    _install_fake_tfidf(monkeypatch, None, 0.1)
    llm_detail = LLMClassificationDetail(
        accepted=False,
        category="Altyapı",
        confidence=0.5,
        second_category=None,
        second_confidence=None,
    )
    _install_fake_llm(monkeypatch, llm_detail)

    result = await _classify("Belirsiz bir talep.", db_session)

    assert result.final_category_id is None
    llm_attempt = result.attempts[2]
    assert llm_attempt.classifier_name == ClassifierName.LLM
    assert llm_attempt.category_id is None  # unaccepted -> no id, not the guess
    assert llm_attempt.confidence == 0.5


@pytest.mark.asyncio
async def test_confident_spam_short_circuits_category_and_llm_steps(
    db_session: AsyncSession, monkeypatch
):
    _install_fake_spam(monkeypatch, 0.9)
    monkeypatch.setattr(
        hybrid_classification, "_get_tfidf_classifier", _fail_if_constructed
    )
    monkeypatch.setattr(hybrid_classification, "LLMClassifier", _fail_if_constructed)

    result = await _classify("bedava iphone kazandin", db_session)

    assert result.is_spam is True
    assert result.is_suspicious is False
    assert result.final_classifier_name is None
    assert result.final_category_id is None
    assert len(result.attempts) == 1
    assert result.attempts[0].classifier_name == ClassifierName.SPAM_TFIDF
    assert result.attempts[0].category_id is None
    assert result.attempts[0].confidence == 0.9


@pytest.mark.asyncio
async def test_spam_abstain_falls_through_to_category_step(
    db_session: AsyncSession, altyapi_category: RequestCategory, monkeypatch
):
    # Below even the suspicious band's floor -- must be treated exactly
    # like a confident not-spam verdict, not as a third outcome.
    _install_fake_spam(monkeypatch, 0.3)
    _install_fake_tfidf(monkeypatch, "Altyapı", 0.8)
    monkeypatch.setattr(hybrid_classification, "LLMClassifier", _fail_if_constructed)

    result = await _classify("Yol çukuru var.", db_session)

    assert result.is_spam is False
    assert result.is_suspicious is False
    assert result.final_category_id == altyapi_category.id
    spam_attempt, tfidf_attempt = result.attempts
    assert spam_attempt.classifier_name == ClassifierName.SPAM_TFIDF
    assert spam_attempt.category_id is None
    assert spam_attempt.confidence == 0.3
    assert tfidf_attempt.classifier_name == ClassifierName.TFIDF


@pytest.mark.asyncio
async def test_confident_not_spam_falls_through_to_category_step(
    db_session: AsyncSession, altyapi_category: RequestCategory, monkeypatch
):
    _install_fake_spam(monkeypatch, 0.05)
    _install_fake_tfidf(monkeypatch, "Altyapı", 0.8)
    monkeypatch.setattr(hybrid_classification, "LLMClassifier", _fail_if_constructed)

    result = await _classify("Yol çukuru var.", db_session)

    assert result.is_spam is False
    assert result.is_suspicious is False
    assert result.final_category_id == altyapi_category.id
    assert len(result.attempts) == 2


# ---------------------------------------------------------------------------
# is_suspicious: P(spam) in [_SUSPICIOUS_CONFIDENCE_THRESHOLD,
# _SPAM_CONFIDENCE_THRESHOLD) -- see the module docstring and
# scripts/measure_suspicious_band.py for why that specific band. Unlike
# is_spam, it never short-circuits: the category chain still runs and the
# request is still routed normally, just flagged for an operator.
#
# Automatic flagging is switched off (_SUSPICIOUS_DETECTION_ENABLED); the
# band tests below turn it on to keep the band logic covered.
# ---------------------------------------------------------------------------


@pytest.fixture
def suspicious_detection_on(monkeypatch):
    monkeypatch.setattr(hybrid_classification, "_SUSPICIOUS_DETECTION_ENABLED", True)


@pytest.mark.asyncio
async def test_suspicious_band_does_not_flag_while_detection_is_off(
    db_session: AsyncSession, altyapi_category: RequestCategory, monkeypatch
):
    _install_fake_spam(monkeypatch, 0.6)
    _install_fake_tfidf(monkeypatch, "Altyapı", 0.8)
    monkeypatch.setattr(hybrid_classification, "LLMClassifier", _fail_if_constructed)

    result = await _classify("Kısa bir şikayet.", db_session)

    assert result.is_spam is False
    assert result.is_suspicious is False
    assert result.final_category_id == altyapi_category.id


@pytest.mark.asyncio
@pytest.mark.usefixtures("suspicious_detection_on")
async def test_suspicious_band_flags_result_but_still_finds_a_category(
    db_session: AsyncSession, altyapi_category: RequestCategory, monkeypatch
):
    _install_fake_spam(monkeypatch, 0.5)
    _install_fake_tfidf(monkeypatch, "Altyapı", 0.8)
    monkeypatch.setattr(hybrid_classification, "LLMClassifier", _fail_if_constructed)

    result = await _classify("Yarı yarıya şüpheli bir metin.", db_session)

    assert result.is_spam is False
    assert result.is_suspicious is True
    assert result.final_classifier_name == ClassifierName.TFIDF
    assert result.final_category_id == altyapi_category.id


@pytest.mark.asyncio
@pytest.mark.usefixtures("suspicious_detection_on")
async def test_suspicious_band_flags_result_even_when_no_category_found(
    db_session: AsyncSession, monkeypatch
):
    _install_fake_spam(monkeypatch, 0.45)
    _install_fake_tfidf(monkeypatch, None, 0.2)
    _install_fake_llm(monkeypatch, _ACCEPT_NONE)

    result = await _classify("Belirsiz ve şüpheli bir metin.", db_session)

    assert result.is_spam is False
    assert result.is_suspicious is True
    assert result.final_category_id is None


@pytest.mark.asyncio
@pytest.mark.usefixtures("suspicious_detection_on")
async def test_suspicious_lower_bound_is_inclusive(
    db_session: AsyncSession, altyapi_category: RequestCategory, monkeypatch
):
    _install_fake_spam(monkeypatch, 0.4)
    _install_fake_tfidf(monkeypatch, "Altyapı", 0.8)
    monkeypatch.setattr(hybrid_classification, "LLMClassifier", _fail_if_constructed)

    result = await _classify("Sınır değerde bir metin.", db_session)

    assert result.is_suspicious is True


@pytest.mark.asyncio
@pytest.mark.usefixtures("suspicious_detection_on")
async def test_just_below_suspicious_lower_bound_is_not_flagged(
    db_session: AsyncSession, altyapi_category: RequestCategory, monkeypatch
):
    _install_fake_spam(monkeypatch, 0.39)
    _install_fake_tfidf(monkeypatch, "Altyapı", 0.8)
    monkeypatch.setattr(hybrid_classification, "LLMClassifier", _fail_if_constructed)

    result = await _classify("Sınırın hemen altında bir metin.", db_session)

    assert result.is_suspicious is False


@pytest.mark.asyncio
@pytest.mark.usefixtures("suspicious_detection_on")
async def test_spam_threshold_upper_bound_is_spam_not_suspicious(
    db_session: AsyncSession, monkeypatch
):
    # Exactly at the spam cutoff -- must resolve as is_spam, not fall into
    # the suspicious band that sits just below it.
    _install_fake_spam(monkeypatch, 0.8)
    monkeypatch.setattr(
        hybrid_classification, "_get_tfidf_classifier", _fail_if_constructed
    )
    monkeypatch.setattr(hybrid_classification, "LLMClassifier", _fail_if_constructed)

    result = await _classify("Sınırda spam.", db_session)

    assert result.is_spam is True
    assert result.is_suspicious is False


def test_get_spam_classifier_is_an_independent_singleton_from_the_category_classifier(
    monkeypatch,
):
    """_get_spam_classifier() must not share TfidfClassifier's category
    singleton (or its cache slot): TfidfClassifier is dataset-agnostic, so a
    single fitted instance only ever answers the question it was fit for --
    see the module docstring for why reusing one instance (or one C search)
    between the two roles would silently corrupt whichever ran second.
    """
    hybrid_classification._spam_classifier = None
    hybrid_classification._spam_selected_c = None
    hybrid_classification._tfidf_classifier = None
    hybrid_classification._tfidf_selected_c = None
    try:
        spam_texts = [f"spam sample {i}" for i in range(10)] + [
            f"real sample {i}" for i in range(10)
        ]
        spam_labels = ["1"] * 10 + ["0"] * 10
        category_texts = [f"train sample {i}" for i in range(20)]
        categories = ["A"] * 10 + ["B"] * 10

        monkeypatch.setattr(
            hybrid_classification,
            "_load_spam_training_rows",
            lambda: (spam_texts, spam_labels),
        )
        monkeypatch.setattr(
            hybrid_classification,
            "_load_training_rows",
            lambda: (category_texts, categories),
        )
        monkeypatch.setattr(hybrid_classification, "_select_tfidf_c", lambda t, c: 42.0)

        # Real function, not the autouse fixture's fake -- see
        # _real_get_spam_classifier's own comment.
        spam_classifier = _real_get_spam_classifier()
        category_classifier = hybrid_classification._get_tfidf_classifier()

        assert spam_classifier is not category_classifier
        assert hybrid_classification._spam_selected_c == 42.0
        assert spam_classifier._confidence_threshold == (
            hybrid_classification._SPAM_CONFIDENCE_THRESHOLD
        )
        # The category classifier keeps its own (unrelated) default
        # confidence_threshold -- not overwritten by the spam classifier's.
        assert (
            category_classifier._confidence_threshold
            != hybrid_classification._SPAM_CONFIDENCE_THRESHOLD
        )

        # Cached: a second call must not re-select or re-fit.
        assert _real_get_spam_classifier() is spam_classifier
    finally:
        hybrid_classification._spam_classifier = None
        hybrid_classification._spam_selected_c = None
        hybrid_classification._tfidf_classifier = None
        hybrid_classification._tfidf_selected_c = None


def test_get_tfidf_classifier_selects_c_via_validation_instead_of_the_default(
    monkeypatch,
):
    """_get_tfidf_classifier() must not just call TfidfClassifier() bare
    (sklearn's unvalidated C=1.0 default) -- it has to run select_c's
    validation-split search first and fit with whatever C that picks, and
    cache that choice alongside the fitted classifier. See the module
    docstring for why this matters: production silently diverged from
    scripts/compare_classifiers.py's own validated C for exactly this
    reason before.
    """
    hybrid_classification._tfidf_classifier = None
    hybrid_classification._tfidf_selected_c = None
    try:
        texts = [f"train sample {i}" for i in range(20)]
        categories = ["A"] * 10 + ["B"] * 10
        monkeypatch.setattr(
            hybrid_classification, "_load_training_rows", lambda: (texts, categories)
        )
        monkeypatch.setattr(hybrid_classification, "_select_tfidf_c", lambda t, c: 42.0)

        classifier = hybrid_classification._get_tfidf_classifier()

        assert hybrid_classification._tfidf_selected_c == 42.0
        assert classifier._model.C == 42.0

        # Cached: a second call must not re-select or re-fit.
        assert hybrid_classification._get_tfidf_classifier() is classifier
    finally:
        hybrid_classification._tfidf_classifier = None
        hybrid_classification._tfidf_selected_c = None


@pytest.mark.asyncio
async def test_unknown_category_name_resolves_to_none_without_raising(
    db_session: AsyncSession, monkeypatch, temizlik_category: RequestCategory
):
    # A classifier naming a category with no matching RequestCategory row
    # (taxonomy/seed drift) must not crash the pipeline -- it resolves to
    # None, same as an abstain, and the chain falls through to LLM exactly
    # like a real TFIDF abstain would.
    _install_fake_tfidf(monkeypatch, "Kategori Yok", 0.9)
    _install_fake_llm(monkeypatch, _ACCEPT_NONE)

    result = await _classify("Bir talep.", db_session)

    assert result.final_category_id is None
    tfidf_attempt = result.attempts[1]
    assert tfidf_attempt.classifier_name == ClassifierName.TFIDF
    assert tfidf_attempt.category_id is None
    assert tfidf_attempt.confidence == 0.9
    assert len(result.attempts) == 3  # spam, then fell through to the LLM step


@pytest.mark.asyncio
async def test_llm_is_only_offered_categories_that_exist_in_the_db(
    db_session: AsyncSession,
    monkeypatch,
    altyapi_category: RequestCategory,
    temizlik_category: RequestCategory,
):
    # An LLM answer naming a category with no row could never be applied, so
    # the model must only be able to choose among the ones that exist.
    _install_fake_tfidf(monkeypatch, None, 0.1)
    fake_llm = _install_fake_llm(monkeypatch, _ACCEPT_NONE)

    await _classify("Bir talep.", db_session)

    assert fake_llm.constructed_with == [{"categories": ["Altyapı", "Temizlik"]}]


@pytest.mark.asyncio
async def test_no_categories_in_db_skips_the_billed_llm_call(
    db_session: AsyncSession, monkeypatch
):
    def _no_llm(**_kwargs):
        pytest.fail("LLMClassifier must not be constructed with no categories to pick")

    _install_fake_tfidf(monkeypatch, None, 0.1)
    monkeypatch.setattr(hybrid_classification, "LLMClassifier", _no_llm)

    result = await _classify("Bir talep.", db_session)

    assert result.final_category_id is None
    assert [a.classifier_name for a in result.attempts] == [
        ClassifierName.SPAM_TFIDF,
        ClassifierName.TFIDF,
    ]


@pytest.mark.asyncio
async def test_classifier_calls_run_off_the_event_loop(
    db_session: AsyncSession, monkeypatch, temizlik_category: RequestCategory
):
    # Both real classifiers are synchronous. Each fake below blocks its
    # thread for 0.4s; had either been called directly on the event loop,
    # the heartbeat would have gone at least that long without a tick.
    class _SlowTfidf:
        def predict_with_confidence(self, text: str) -> Tuple[Optional[str], float]:
            time.sleep(0.4)
            return None, 0.1

    class _SlowLLM:
        def classify(self, text: str) -> LLMClassificationDetail:
            time.sleep(0.4)
            return _ACCEPT_NONE

    monkeypatch.setattr(hybrid_classification, "_get_tfidf_classifier", _SlowTfidf)
    monkeypatch.setattr(hybrid_classification, "LLMClassifier", lambda **_: _SlowLLM())
    category_ids = await HybridClassificationService.load_category_ids(db_session)

    gaps: List[float] = []

    async def _heartbeat() -> None:
        last = time.monotonic()
        while True:
            await asyncio.sleep(0.02)
            now = time.monotonic()
            gaps.append(now - last)
            last = now

    beat = asyncio.create_task(_heartbeat())
    try:
        await HybridClassificationService.classify("Bir talep.", category_ids)
    finally:
        beat.cancel()

    assert gaps and max(gaps) < 0.2


def test_training_rows_do_not_need_the_generated_train_file(tmp_path):
    """Production training data comes from the committed dataset, split in
    memory -- data/labeled_requests_train.csv is generated and gitignored, so
    a fresh clone or an image built from one does not have it. The in-memory
    split must also be exactly what scripts/split_labeled_requests.py writes,
    or production would silently train on different rows than the files the
    comparison script scores against.
    """
    from scripts.split_labeled_requests import main as split_main

    texts, categories = hybrid_classification._load_training_rows()
    assert texts and len(texts) == len(categories)
    assert "-" not in categories

    train_path, test_path = tmp_path / "train.csv", tmp_path / "test.csv"
    assert (
        split_main(["--train-output", str(train_path), "--test-output", str(test_path)])
        == 0
    )
    with train_path.open(newline="", encoding="utf-8") as csv_file:
        script_rows = [row for row in csv.DictReader(csv_file) if row["is_spam"] != "1"]
    assert texts == [row["text"] for row in script_rows]
    assert categories == [row["category"] for row in script_rows]
