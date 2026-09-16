from enum import Enum


class SlaStatus(str, Enum):
    """Lifecycle and breach status of a request relative to its SLA policy."""

    NO_POLICY = "NO_POLICY"
    COMPLIANT = "COMPLIANT"
    APPROACHING = "APPROACHING"
    BREACHED = "BREACHED"
    RESOLVED_WITHIN_TARGET = "RESOLVED_WITHIN_TARGET"
    RESOLVED_AFTER_BREACH = "RESOLVED_AFTER_BREACH"
