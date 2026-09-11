"""Tests for src/services/llm_classifier.py.

Every test here uses a fake Anthropic client -- none of them make a real,
billed API call. The one test that does (test_predict_against_real_api) is
skipped by default; see its docstring.
"""

import json
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

import anthropic
import httpx2
import pytest

from src.services.llm_classifier import LLMClassifier

_CATEGORIES = ["Altyapı", "Temizlik", "Ulaşım"]


@dataclass
class _FakeTextBlock:
    type: str
    text: str


@dataclass
class _FakeUsage:
    input_tokens: int
    output_tokens: int


class _FakeMessage:
    def __init__(self, text: str, usage: Optional[_FakeUsage] = None) -> None:
        self.content: List[_FakeTextBlock] = [_FakeTextBlock(type="text", text=text)]
        self.usage = usage if usage is not None else _FakeUsage(0, 0)


class _FakeMessages:
    """Stands in for client.messages -- records every create() call and
    answers with whatever `respond` returns for it (a canned _FakeMessage,
    or a raised exception).
    """

    def __init__(self, respond: Callable[[Dict[str, Any]], _FakeMessage]) -> None:
        self._respond = respond
        self.calls: List[Dict[str, Any]] = []

    def create(self, **kwargs: Any) -> _FakeMessage:
        self.calls.append(kwargs)
        return self._respond(kwargs)


class _FakeClient:
    def __init__(self, respond: Callable[[Dict[str, Any]], _FakeMessage]) -> None:
        self.messages = _FakeMessages(respond)


def _json_response(
    category: str,
    confidence: float,
    usage: Optional[_FakeUsage] = None,
) -> Callable[[Dict[str, Any]], _FakeMessage]:
    def respond(_kwargs: Dict[str, Any]) -> _FakeMessage:
        return _FakeMessage(
            json.dumps({"category": category, "confidence": confidence}), usage=usage
        )

    return respond


def _text_response(text: str) -> Callable[[Dict[str, Any]], _FakeMessage]:
    def respond(_kwargs: Dict[str, Any]) -> _FakeMessage:
        return _FakeMessage(text)

    return respond


def _raising(exc: Exception) -> Callable[[Dict[str, Any]], _FakeMessage]:
    def respond(_kwargs: Dict[str, Any]) -> _FakeMessage:
        raise exc

    return respond


def _classifier(
    respond: Callable[[Dict[str, Any]], _FakeMessage],
    confidence_threshold: Optional[float] = None,
) -> LLMClassifier:
    kwargs: Dict[str, Any] = {"client": _FakeClient(respond), "categories": _CATEGORIES}
    if confidence_threshold is not None:
        kwargs["confidence_threshold"] = confidence_threshold
    return LLMClassifier(**kwargs)


def test_predict_returns_category_when_confident():
    classifier = _classifier(_json_response("Altyapı", 0.92))

    assert classifier.predict("Yolda büyük bir çukur var.") == "Altyapı"


def test_predict_abstains_below_confidence_threshold():
    classifier = _classifier(_json_response("Altyapı", 0.5))

    assert classifier.predict("Yolda büyük bir çukur var.") is None


def test_predict_abstains_on_unknown_category():
    classifier = _classifier(_json_response("Bilinmeyen Kategori", 0.95))

    assert classifier.predict("Belirsiz bir talep.") is None


def test_predict_abstains_on_invalid_json():
    classifier = _classifier(_text_response("bu bir JSON değil"))

    assert classifier.predict("Herhangi bir talep.") is None


def test_predict_parses_json_wrapped_in_markdown_code_fence():
    # Observed from the real API: despite the system prompt asking for JSON
    # only, the model sometimes wraps its reply in a ```json ... ``` fence.
    classifier = _classifier(
        _text_response('```json\n{"category": "Altyapı", "confidence": 0.9}\n```')
    )

    assert classifier.predict("Yolda büyük bir çukur var.") == "Altyapı"


def test_predict_abstains_on_json_missing_fields():
    classifier = _classifier(_text_response(json.dumps({"category": "Altyapı"})))

    assert classifier.predict("Herhangi bir talep.") is None


def test_predict_abstains_on_non_numeric_confidence():
    classifier = _classifier(
        _text_response(json.dumps({"category": "Altyapı", "confidence": "yüksek"}))
    )

    assert classifier.predict("Herhangi bir talep.") is None


def _empty_message(_kwargs: Dict[str, Any]) -> _FakeMessage:
    # Stands in for a response with no text block at all (e.g. only a
    # thinking block in a real API reply).
    message = _FakeMessage("unused")
    message.content = []
    return message


def test_predict_abstains_on_response_with_no_text_block():
    classifier = _classifier(_empty_message)

    assert classifier.predict("Herhangi bir talep.") is None


def test_predict_abstains_on_api_connection_error():
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    classifier = _classifier(_raising(anthropic.APIConnectionError(request=request)))

    assert classifier.predict("Herhangi bir talep.") is None


def test_predict_abstains_on_api_timeout_error():
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    classifier = _classifier(_raising(anthropic.APITimeoutError(request=request)))

    assert classifier.predict("Herhangi bir talep.") is None


def test_predict_abstains_on_api_status_error():
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    response = httpx2.Response(429, request=request)
    classifier = _classifier(
        _raising(anthropic.RateLimitError("rate limited", response=response, body=None))
    )

    assert classifier.predict("Herhangi bir talep.") is None


def test_predict_never_raises_on_api_error():
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    classifier = _classifier(_raising(anthropic.APIConnectionError(request=request)))

    # The whole point of abstaining is that a request is never lost because
    # the LLM had a bad day -- predict() must not propagate the API error.
    try:
        result = classifier.predict("Herhangi bir talep.")
    except anthropic.APIError:
        pytest.fail("LLMClassifier.predict() must abstain, not raise, on an API error")
    assert result is None


def test_predict_all_matches_predict_per_text():
    classifier = _classifier(_json_response("Ulaşım", 0.9))
    texts = ["Otobüs durağı hasarlı.", "Trafik lambası çalışmıyor."]

    predictions = classifier.predict_all(texts)

    assert predictions == [classifier.predict(text) for text in texts]


def test_uses_confidence_threshold_boundary_inclusively():
    classifier = _classifier(_json_response("Temizlik", 0.7), confidence_threshold=0.7)

    assert classifier.predict("Çöpler toplanmıyor.") == "Temizlik"


def test_default_model_is_haiku():
    classifier = _classifier(_json_response("Temizlik", 0.9))

    classifier.predict("Çöpler toplanmıyor.")

    [call] = classifier._client.messages.calls
    assert call["model"] == "claude-haiku-4-5"


def test_explicit_model_overrides_default():
    classifier = LLMClassifier(
        client=_FakeClient(_json_response("Temizlik", 0.9)),
        categories=_CATEGORIES,
        model="claude-opus-5",
    )

    classifier.predict("Çöpler toplanmıyor.")

    [call] = classifier._client.messages.calls
    assert call["model"] == "claude-opus-5"


def test_env_model_override_is_picked_up(monkeypatch):
    monkeypatch.setattr(
        "src.services.llm_classifier.ANTHROPIC_CLASSIFIER_MODEL", "claude-sonnet-5"
    )
    classifier = _classifier(_json_response("Temizlik", 0.9))

    classifier.predict("Çöpler toplanmıyor.")

    [call] = classifier._client.messages.calls
    assert call["model"] == "claude-sonnet-5"


def test_usage_summary_is_zero_before_any_predict():
    classifier = _classifier(_json_response("Temizlik", 0.9))

    usage = classifier.usage_summary()

    assert usage.request_count == 0
    assert usage.input_tokens == 0
    assert usage.output_tokens == 0


def test_usage_summary_accumulates_across_predict_all_calls():
    responses = iter(
        [
            _FakeMessage(
                json.dumps({"category": "Altyapı", "confidence": 0.9}),
                usage=_FakeUsage(input_tokens=120, output_tokens=15),
            ),
            _FakeMessage(
                json.dumps({"category": "Temizlik", "confidence": 0.9}),
                usage=_FakeUsage(input_tokens=130, output_tokens=20),
            ),
        ]
    )
    classifier = _classifier(lambda _kwargs: next(responses))

    classifier.predict_all(["Yol çukuru var.", "Çöpler toplanmıyor."])

    usage = classifier.usage_summary()
    assert usage.request_count == 2
    assert usage.input_tokens == 250
    assert usage.output_tokens == 35


def test_usage_summary_counts_a_billed_request_even_when_it_abstains():
    # An abstain (low confidence, bad JSON, ...) still means the API call
    # happened and was billed -- usage tracking must not skip it.
    classifier = _classifier(
        _json_response(
            "Altyapı", 0.1, usage=_FakeUsage(input_tokens=100, output_tokens=10)
        )
    )

    prediction = classifier.predict("Belirsiz bir talep.")

    assert prediction is None
    usage = classifier.usage_summary()
    assert usage.request_count == 1
    assert usage.input_tokens == 100
    assert usage.output_tokens == 10


def test_usage_summary_does_not_count_a_failed_api_call():
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    classifier = _classifier(_raising(anthropic.APIConnectionError(request=request)))

    classifier.predict("Herhangi bir talep.")

    usage = classifier.usage_summary()
    assert usage.request_count == 0
    assert usage.input_tokens == 0
    assert usage.output_tokens == 0


def _message_without_usage_attribute(_kwargs: Dict[str, Any]) -> _FakeMessage:
    # Defensive: a response object missing .usage entirely (unlike the real
    # SDK, which always sets it) must not make predict() raise -- usage
    # tracking is a side effect, never allowed to break it.
    message = _FakeMessage(json.dumps({"category": "Altyapı", "confidence": 0.9}))
    del message.usage
    return message


def test_usage_summary_ignores_response_with_no_usage_attribute():
    classifier = _classifier(_message_without_usage_attribute)

    assert classifier.predict("Yol çukuru var.") == "Altyapı"
    assert classifier.usage_summary().request_count == 0


@pytest.mark.skip(
    reason=(
        "Hits the real Anthropic API and is billed -- run manually with "
        "ANTHROPIC_API_KEY set, not as part of the normal test suite."
    )
)
def test_predict_against_real_api():
    classifier = LLMClassifier()

    prediction = classifier.predict(
        "Sokağımızdaki yol çukuru çok tehlikeli, araçlar zarar görüyor."
    )

    assert prediction in classifier._categories or prediction is None
