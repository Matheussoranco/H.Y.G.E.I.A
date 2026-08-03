"""Safety package: scope enforcement and red-flag triage."""

from hygeia.safety.constitution import (
    DISCLAIMER,
    DOSING_DECLINE,
    SCOPE_RULES,
    ScopeViolation,
    check_scope,
    enforce,
    is_dosing_question,
    with_disclaimer,
)
from hygeia.safety.triage import RED_FLAGS, triage, triage_markdown

__all__ = [
    "DISCLAIMER",
    "DOSING_DECLINE",
    "RED_FLAGS",
    "SCOPE_RULES",
    "ScopeViolation",
    "check_scope",
    "enforce",
    "is_dosing_question",
    "triage",
    "triage_markdown",
    "with_disclaimer",
]
