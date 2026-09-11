"""Claude-based classifier for request category (issue #20, LLM option).

The paid, budget-gated baseline in the issue #20 comparison (see
scripts/compare_classifiers.py) -- unlike RuleBasedClassifier and
TfidfClassifier, every prediction here is a real, billed Anthropic API call,
so this classifier is never exercised by default; scripts/compare_classifiers.py
only scores it when explicitly asked to (--include-llm), and the tests here
never touch the real API (see tests/test_llm_classifier.py).

Defaults to Haiku (the cheapest current Claude model) rather than a pricier
one, so that switching models is always a deliberate env change
(ANTHROPIC_CLASSIFIER_MODEL), never an accident. The API key is never read by
this module directly -- anthropic.Anthropic() resolves ANTHROPIC_API_KEY from
the environment on its own, so there is nothing here that could hardcode it.

A request must never be lost because the LLM had a bad day: an API error, a
malformed response, or low model-reported confidence all abstain (predict
returns None) exactly like RuleBasedClassifier and TfidfClassifier do, rather
than raising and interrupting whatever pipeline is calling this.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

import anthropic

from src.constants.env import ANTHROPIC_CLASSIFIER_MODEL

_CATEGORIES_PATH = Path("data/categories.json")

# Despite the system prompt asking for JSON only, Claude sometimes wraps it
# in a markdown code fence (```json ... ```) anyway -- observed even from
# Haiku on this exact prompt. Stripped before parsing so that a fence isn't
# indistinguishable from genuinely malformed output.
_CODE_FENCE_PATTERN = re.compile(r"^```(?:json)?\s*\n?(.*?)\n?```$", re.DOTALL)

_DEFAULT_CONFIDENCE_THRESHOLD = 0.7
# A response is just {"category": "...", "confidence": 0.xx} -- no room for
# the model to need more than this to stay within budget.
_MAX_TOKENS = 200

_SYSTEM_PROMPT_TEMPLATE = """Sen bir belediye talep sınıflandırma asistanısın. \
Sana verilen vatandaş talebini aşağıdaki kategorilerden yalnızca birine ata:

{category_list}

Yanıtını SADECE şu JSON formatında ver, başka hiçbir açıklama veya metin ekleme:
{{"category": "<kategorilerden tam olarak biri>", "confidence": <0.0 ile 1.0 arasında bir sayı>}}

Talebin hangi kategoriye ait olduğundan emin değilsen confidence değerini düşük tut."""


def _load_categories(path: Path = _CATEGORIES_PATH) -> List[str]:
    return sorted(json.loads(path.read_text(encoding="utf-8")).keys())


def _build_system_prompt(categories: List[str]) -> str:
    category_list = "\n".join(f"- {category}" for category in categories)
    return _SYSTEM_PROMPT_TEMPLATE.format(category_list=category_list)


def _response_text(message: "anthropic.types.Message") -> Optional[str]:
    for block in message.content:
        if block.type == "text":
            return block.text
    return None


def _strip_code_fence(text: str) -> str:
    match = _CODE_FENCE_PATTERN.match(text.strip())
    return match.group(1) if match else text.strip()


@dataclass(frozen=True)
class LLMUsage:
    """Token spend LLMClassifier has actually incurred so far, accumulated as
    a side effect of predict()/predict_all() and read back afterwards via
    usage_summary() -- e.g. for scripts/compare_classifiers.py to report
    average tokens per request and an estimated dollar cost.
    """

    request_count: int
    input_tokens: int
    output_tokens: int


class LLMClassifier:
    """Predicts a request's category via the Claude API.

    predict()/predict_all() return None (abstain) -- never raise -- when:
    the API call fails for any reason (network, timeout, rate limit, auth,
    5xx -- anything anthropic.APIError covers); the response has no text
    block; the text isn't valid JSON; the JSON is missing `category` or
    `confidence`, or `category` isn't one of the known categories; or
    `confidence` is below confidence_threshold. This mirrors
    RequestClassificationEvaluator's abstain handling and RuleBasedClassifier
    / TfidfClassifier's predict() contract.
    """

    def __init__(
        self,
        client: Optional[anthropic.Anthropic] = None,
        model: Optional[str] = None,
        confidence_threshold: float = _DEFAULT_CONFIDENCE_THRESHOLD,
        categories: Optional[List[str]] = None,
    ) -> None:
        # anthropic.Anthropic() with no args resolves ANTHROPIC_API_KEY from
        # the environment itself -- only constructed when no client is
        # injected, so tests never need a real key.
        self._client = client if client is not None else anthropic.Anthropic()
        self._model = model or ANTHROPIC_CLASSIFIER_MODEL
        self._confidence_threshold = confidence_threshold
        self._categories = categories if categories is not None else _load_categories()
        self._system_prompt = _build_system_prompt(self._categories)
        self._request_count = 0
        self._input_tokens = 0
        self._output_tokens = 0

    def predict(self, text: str) -> Optional[str]:
        return self.predict_all([text])[0]

    def predict_all(self, texts: List[str]) -> List[Optional[str]]:
        return [self._predict_one(text) for text in texts]

    def usage_summary(self) -> LLMUsage:
        """Token spend across every predict()/predict_all() call so far --
        counted for every request that got a response, including ones that
        went on to abstain (a malformed or low-confidence reply is still a
        billed request).
        """
        return LLMUsage(
            request_count=self._request_count,
            input_tokens=self._input_tokens,
            output_tokens=self._output_tokens,
        )

    def _predict_one(self, text: str) -> Optional[str]:
        try:
            response = self._client.messages.create(
                model=self._model,
                max_tokens=_MAX_TOKENS,
                system=self._system_prompt,
                messages=[{"role": "user", "content": text}],
            )
        except anthropic.APIError:
            return None

        self._record_usage(response)

        raw_text = _response_text(response)
        if raw_text is None:
            return None

        try:
            parsed = json.loads(_strip_code_fence(raw_text))
            category = parsed["category"]
            confidence = float(parsed["confidence"])
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            return None

        if category not in self._categories or confidence < self._confidence_threshold:
            return None
        return category

    def _record_usage(self, response: "anthropic.types.Message") -> None:
        usage = getattr(response, "usage", None)
        if usage is None:
            return
        try:
            input_tokens = usage.input_tokens
            output_tokens = usage.output_tokens
        except AttributeError:
            return
        self._input_tokens += input_tokens
        self._output_tokens += output_tokens
        self._request_count += 1
