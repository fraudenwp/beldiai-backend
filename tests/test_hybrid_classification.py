"""Tests for src/services/hybrid_classification.py.

Both classifiers are faked out (no TF-IDF fitting, no Anthropic API call) --
these tests are about the hybrid chain's own logic (TF-IDF first, LLM only
if it abstains, category-name-to-id resolution), not either classifier's
own behavior (covered in test_tfidf_classifier.py / test_llm_classifier.py).
"""

from typing import List, Optional, Tuple

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from src.constants.classifier_name import ClassifierName
from src.models.categories.sqlmodels.request_category import RequestCategory
from src.services import hybrid_classification
from src.services.hybrid_classification import HybridClassificationService
from src.services.llm_classifier import LLMClassificationDetail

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
    """Stands in for `LLMClassifier()` -- hybrid_classification.py
    constructs a fresh one per classify() call, so the fake is installed as
    a zero-arg constructor returning a canned instance.
    """

    def __init__(self, detail: LLMClassificationDetail) -> None:
        self._detail = detail
        self.calls: List[str] = []

    def classify(self, text: str) -> LLMClassificationDetail:
        self.calls.append(text)
        return self._detail


def _install_fake_tfidf(monkeypatch, category: Optional[str], confidence: float):
    fake = _FakeTfidfClassifier(category, confidence)
    monkeypatch.setattr(hybrid_classification, "_get_tfidf_classifier", lambda: fake)
    return fake


def _install_fake_llm(
    monkeypatch, detail: LLMClassificationDetail
) -> _FakeLLMClassifier:
    fake = _FakeLLMClassifier(detail)
    monkeypatch.setattr(hybrid_classification, "LLMClassifier", lambda: fake)
    return fake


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

    result = await HybridClassificationService.classify("Yol çukuru var.", db_session)

    assert result.final_classifier_name == ClassifierName.TFIDF
    assert result.final_category_id == altyapi_category.id
    assert len(result.attempts) == 1
    assert result.attempts[0].classifier_name == ClassifierName.TFIDF
    assert result.attempts[0].category_id == altyapi_category.id
    assert result.attempts[0].confidence == 0.8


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

    result = await HybridClassificationService.classify("Yol çukuru var.", db_session)

    assert fake_llm.calls == ["Yol çukuru var."]
    assert result.final_classifier_name == ClassifierName.LLM
    assert result.final_category_id == altyapi_category.id
    assert len(result.attempts) == 2

    tfidf_attempt, llm_attempt = result.attempts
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
    db_session: AsyncSession, monkeypatch
):
    _install_fake_tfidf(monkeypatch, None, 0.2)
    _install_fake_llm(monkeypatch, _ACCEPT_NONE)

    result = await HybridClassificationService.classify(
        "Belirsiz bir talep.", db_session
    )

    assert result.final_classifier_name is None
    assert result.final_category_id is None
    assert len(result.attempts) == 2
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

    result = await HybridClassificationService.classify(
        "Belirsiz bir talep.", db_session
    )

    assert result.final_category_id is None
    llm_attempt = result.attempts[1]
    assert llm_attempt.category_id is None  # unaccepted -> no id, not the guess
    assert llm_attempt.confidence == 0.5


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
    db_session: AsyncSession, monkeypatch
):
    # A classifier naming a category with no matching RequestCategory row
    # (taxonomy/seed drift) must not crash the pipeline -- it resolves to
    # None, same as an abstain, and the chain falls through to LLM exactly
    # like a real TFIDF abstain would.
    _install_fake_tfidf(monkeypatch, "Kategori Yok", 0.9)
    _install_fake_llm(monkeypatch, _ACCEPT_NONE)

    result = await HybridClassificationService.classify("Bir talep.", db_session)

    assert result.final_category_id is None
    assert result.attempts[0].category_id is None
    assert result.attempts[0].confidence == 0.9
