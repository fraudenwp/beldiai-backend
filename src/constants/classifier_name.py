from enum import Enum


class ClassifierName(str, Enum):
    """Which step of the hybrid classification chain produced a
    RequestClassificationHistory row -- TFIDF and LLM are model attempts (see
    src/services/hybrid_classification.py); OPERATOR is a human directly
    setting Request.request_category_id (see RequestCRUD.update_request).

    SYSTEM marks a row classify_request_task writes for a failure that
    isn't really "TFIDF/LLM tried and abstained" -- both classifiers already
    turn their own ordinary failure modes (a low-confidence answer, an
    Anthropic API error) into a clean abstain without raising, so anything
    that reaches the task's own error handler is an infrastructure-level
    problem (a DB error, the training CSV being unreadable, ...), not a
    classifier's opinion. Labeling that LLM or TFIDF would misattribute it
    to a model that may never have been reached.
    """

    TFIDF = "tfidf"
    LLM = "llm"
    OPERATOR = "operator"
    SYSTEM = "system"
