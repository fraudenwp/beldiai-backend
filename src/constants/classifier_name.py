from enum import Enum


class ClassifierName(str, Enum):
    """Which step of the hybrid classification chain produced a
    RequestClassificationHistory row -- SPAM_TFIDF, TFIDF and LLM are model
    attempts (see src/services/hybrid_classification.py); OPERATOR is a
    human directly setting Request.request_category_id and/or Request.is_spam
    (see RequestCRUD.update_request). The two corrections share this one
    classifier_name value rather than needing a second ("SPAM_OPERATOR")
    -- which field was actually corrected is carried by which of
    predicted_category_id / overridden_is_spam the row has set, not by
    classifier_name itself; see RequestClassificationHistory's own model
    docstring for the full rationale.

    SPAM_TFIDF is the spam-detection step that runs before category
    classification. It never resolves a category, so its rows always have
    predicted_category_id NULL; confidence there is the model's spam
    probability, not a category confidence -- a different meaning than
    TFIDF/LLM rows' confidence, distinguished only by which classifier_name
    a reader is looking at.

    SYSTEM marks a row classify_request_task writes for a failure that
    isn't really "a classifier tried and abstained" -- every classifier
    already turns its own ordinary failure modes (a low-confidence answer,
    an Anthropic API error) into a clean abstain without raising, so
    anything that reaches the task's own error handler is an
    infrastructure-level problem (a DB error, the training CSV being
    unreadable, ...), not a classifier's opinion. Labeling that LLM, TFIDF
    or SPAM_TFIDF would misattribute it to a model that may never have been
    reached.
    """

    SPAM_TFIDF = "spam_tfidf"
    TFIDF = "tfidf"
    LLM = "llm"
    OPERATOR = "operator"
    SYSTEM = "system"
