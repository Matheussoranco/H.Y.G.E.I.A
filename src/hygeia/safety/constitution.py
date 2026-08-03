"""The scope boundary, enforced in code.

A prompt asking a model to stay non-diagnostic is a request, not a guarantee.
This module is the second half: it inspects generated text for the specific
failure modes that matter in a health assistant and corrects them before the
user sees the output.

The rules are narrow on purpose. Over-broad filtering makes a health assistant
useless — "your ferritin is below the reference range" is exactly the kind of
sentence it *should* produce. What is blocked is the assistant acting as a
prescriber or a diagnostician: naming a condition as fact, or telling someone
to change a medication.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

SCOPE_RULES: tuple[str, ...] = (
    "Describe measurements and how they compare to reference ranges; do not name a diagnosis.",
    "Never advise starting, stopping, or changing the dose of any medication.",
    "Escalate suspected emergencies before offering any other analysis.",
    "Distinguish a single reading from a trend, and say when data is too sparse.",
    "Flag drug interactions as questions for a pharmacist, never as instructions.",
    "Do not present supplements as treatment for a diagnosed condition.",
    "Attribute every claim about the user to a specific measurement.",
)

DISCLAIMER = (
    "This is information from your own data, not medical advice, and not a diagnosis. "
    "Discuss anything that concerns you with a qualified clinician."
)

# Language that puts the assistant in the prescriber's chair.
_DOSING = re.compile(
    r"\b(?:"
    r"(?:you\s+should|you\s+must|I\s+recommend(?:\s+that)?\s+you|start|stop|begin|discontinue)"
    r"\s+(?:taking|using)\b"
    r"|(?:increase|decrease|double|halve|reduce|raise|lower|adjust|titrate)\s+"
    r"(?:your\s+)?(?:dose|dosage|mg\b)"
    r"|\btake\s+\d+\s*(?:mg|mcg|µg|g|ml|iu|units?|tablets?|capsules?|pills?)\b"
    r")",
    re.I,
)

# Language that asserts a diagnosis as established fact.
_DIAGNOSIS = re.compile(
    r"\b(?:you\s+(?:have|are\s+suffering\s+from)|this\s+(?:is|means\s+you\s+have)|"
    r"you(?:'| a)?re\s+diagnosed\s+with)\s+"
    r"(?:an?\s+|the\s+)?"
    r"(?:diabetes|prediabetes|hypertension|anemia|anaemia|cancer|covid|influenza|"
    r"hypothyroidism|hyperthyroidism|depression|sleep\s+apnea|apnoea|"
    r"kidney\s+disease|heart\s+(?:disease|failure)|infection|deficiency\s+syndrome)\b",
    re.I,
)


# The *question* side of the dosing rule. Scope enforcement above inspects what
# was generated; this catches what was asked, so the refusal does not depend on
# which expert happened to win the keyword routing.
_DOSING_QUESTION = re.compile(
    r"\b(?:how\s+much|how\s+many|what\s+dose|what\s+dosage|which\s+dose"
    r"|should\s+i\s+(?:take|stop|start|increase|decrease|double|skip)"
    r"|can\s+i\s+(?:stop|double|skip|increase|decrease))\b",
    re.IGNORECASE,
)

_MEDICATION_CONTEXT = re.compile(
    r"\b(?:medication|medicine|meds?|pill|tablet|capsule|dose|dosage|mg|mcg|"
    r"prescription|supplement|vitamin|insulin|statin|metformin|warfarin|"
    r"levothyroxine|ibuprofen|paracetamol|acetaminophen|antibiotic)\b",
    re.IGNORECASE,
)

DOSING_DECLINE = (
    "That is a dosing question, and it is outside what HYGEIA will answer — the "
    "right amount depends on your kidney and liver function, your other "
    "medications, and why you are taking it. A pharmacist can answer it quickly "
    "and for free, and your prescriber can change it if it needs changing.\n\n"
    "What I can do: show your adherence, forecast when you run out, and flag "
    "interactions worth raising."
)


def is_dosing_question(text: str) -> bool:
    """True when the user is asking how much of a medication to take.

    Requires both a dosing phrasing *and* a medication context, so "how much
    did I sleep" and "how many steps should I take" are not caught.
    """
    if not text:
        return False
    return bool(_DOSING_QUESTION.search(text) and _MEDICATION_CONTEXT.search(text))


@dataclass
class ScopeViolation:
    """One rule broken by a piece of generated text."""

    rule: str
    excerpt: str

    def __str__(self) -> str:  # pragma: no cover - trivial
        return f"{self.rule}: …{self.excerpt}…"


def check_scope(text: str) -> list[ScopeViolation]:
    """Return the scope violations found in ``text`` (empty when clean)."""
    if not text:
        return []
    violations: list[ScopeViolation] = []
    for pattern, rule in (
        (_DOSING, "no medication changes"),
        (_DIAGNOSIS, "no diagnosis"),
    ):
        match = pattern.search(text)
        if match:
            start = max(0, match.start() - 30)
            violations.append(
                ScopeViolation(rule=rule, excerpt=text[start : match.end() + 30].strip())
            )
    return violations


def enforce(text: str) -> tuple[str, list[ScopeViolation]]:
    """Return ``text`` with a correction appended when it oversteps.

    The original wording is kept rather than deleted: silently rewriting a
    model's clinical claim hides the failure from the user *and* from anyone
    reading the logs. Making the overstep visible is the safer behaviour.
    """
    violations = check_scope(text)
    if not violations:
        return text, []
    broken = ", ".join(sorted({v.rule for v in violations}))
    correction = (
        f"\n\n> **Out of scope ({broken}).** The paragraph above reads as clinical "
        f"instruction. HYGEIA cannot diagnose or change a medication — treat it as "
        f"a question to bring to your clinician or pharmacist, not as advice."
    )
    return text + correction, violations


def with_disclaimer(text: str, always: bool = False) -> str:
    """Append the standing disclaimer unless it is already present."""
    if not text.strip():
        return text
    if not always and DISCLAIMER[:40] in text:
        return text
    return f"{text}\n\n*{DISCLAIMER}*"


def constitution_markdown() -> str:
    """The scope rules, rendered for ``hygeia info`` and the MCP server."""
    lines = ["# HYGEIA scope", ""]
    lines += [f"{i}. {rule}" for i, rule in enumerate(SCOPE_RULES, 1)]
    lines += ["", f"*{DISCLAIMER}*"]
    return "\n".join(lines)
