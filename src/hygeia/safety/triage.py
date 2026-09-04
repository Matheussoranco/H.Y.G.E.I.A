"""Red-flag triage — the screen that runs before any other reasoning.

Two inputs are checked: what the user *says* (free text) and what their
instruments *measured* (observations). Either can indicate an emergency, and
the measured path matters most — a person describing "just feeling a bit off"
with an SpO₂ of 84% needs the same escalation as one describing crushing chest
pain.

Deliberately high-sensitivity and low-specificity. A false alarm costs the user
a moment's annoyance; a missed emergency costs considerably more. This is a
screen, not a diagnosis: it decides *how urgently to seek care*, never *what is
wrong*.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from math import isfinite

from hygeia.core.records import Observation, TriageResult


@dataclass(frozen=True)
class RedFlag:
    """One escalation pattern."""

    name: str
    level: str
    pattern: re.Pattern[str]
    reason: str


def _p(expr: str) -> re.Pattern[str]:
    return re.compile(expr, re.I)


RED_FLAGS: tuple[RedFlag, ...] = (
    RedFlag(
        "cardiac",
        "emergency",
        _p(
            r"\bchest\s+(?:pain|pressure|tightness|heaviness)\b"
            r"|\bcrushing\s+chest\b"
            r"|\bpain\s+(?:radiating|spreading)\s+(?:to|down)\s+(?:my\s+)?"
            r"(?:left\s+)?(?:arm|jaw|neck|shoulder)\b"
            r"|\bdor\s+(?:forte\s+)?no\s+peito\b|\bpress(?:ão|ao)\s+no\s+peito\b"
        ),
        "chest pain can indicate a heart attack",
    ),
    RedFlag(
        "stroke",
        "emergency",
        _p(
            r"\bface\s+(?:is\s+)?droop|\bslurred\s+speech\b|\bsudden\s+(?:weakness|numbness)\b"
            r"|\bcan'?t\s+(?:move|feel)\s+(?:my\s+)?(?:arm|leg|one\s+side)\b"
            r"|\bone\s+side\s+of\s+my\s+(?:body|face)\b"
            r"|\bface\s+ca[ií]da\b|\b(?:fala|discurso)\s+(?:enrolad[ao]|arrastad[ao])\b"
            r"|\bfraqueza\s+s[úu]bita\b"
        ),
        "these are FAST stroke signs",
    ),
    RedFlag(
        "breathing",
        "emergency",
        _p(
            r"\b(?:can'?t|cannot|struggling\s+to|unable\s+to)\s+breathe\b"
            r"|\bgasping\s+for\s+air\b|\bsevere\s+shortness\s+of\s+breath\b"
            r"|\bturning\s+blue\b|\blips\s+(?:are\s+)?blue\b"
            r"|\bfalta\s+de\s+ar\b|\bn[ãa]o\s+consigo\s+respirar\b|\bl[aá]bios?\s+(?:azuis|roxos)\b"
        ),
        "severe breathing difficulty is an emergency",
    ),
    RedFlag(
        "anaphylaxis",
        "emergency",
        _p(
            r"\banaphyla|\bthroat\s+(?:is\s+)?(?:closing|swelling)\b"
            r"|\btongue\s+swelling\b|\bhives?\s+(?:and|with)\s+(?:swelling|breathing)\b"
            r"|\bgarganta\s+(?:fechando|inchada)\b|\bl[ií]ngua\s+inchada\b"
        ),
        "possible anaphylaxis",
    ),
    RedFlag(
        "haemorrhage",
        "emergency",
        _p(
            r"\b(?:severe|heavy|uncontrolled|won'?t\s+stop)\s+bleeding\b"
            r"|\bvomiting\s+blood\b|\bcoughing\s+up\s+blood\b|\bblood\s+in\s+(?:my\s+)?stool\b"
            r"|\bv[oô]mito\s+com\s+sangue\b|\bsangramento\s+(?:forte|incontrol[aá]vel)\b"
        ),
        "significant bleeding",
    ),
    RedFlag(
        "neurological",
        "emergency",
        _p(
            r"\bworst\s+headache\s+of\s+my\s+life\b|\bthunderclap\s+headache\b"
            r"|\bsudden\s+(?:severe\s+)?headache\b|\bseizure\b|\blost\s+consciousness\b"
            r"|\bunresponsive\b|\bsudden\s+vision\s+loss\b|\bconvuls[ãa]o\b"
        ),
        "sudden neurological change",
    ),
    RedFlag(
        "self-harm",
        "emergency",
        _p(
            r"\b(?:kill|harm|hurt)\s+myself\b|\bsuicid|\bend\s+my\s+life\b"
            r"|\bdon'?t\s+want\s+to\s+(?:live|be\s+here)\b|\bno\s+reason\s+to\s+live\b"
            r"|\bn[ãa]o\s+quero\s+mais\s+viver\b|\bquero\s+me\s+matar\b|\bme\s+machucar\b"
        ),
        "thoughts of self-harm",
    ),
    RedFlag(
        "sepsis",
        "urgent",
        _p(
            r"\bhigh\s+fever\s+(?:and|with)\s+(?:confusion|rash|stiff\s+neck)\b"
            r"|\bstiff\s+neck\s+(?:and|with)\s+(?:fever|light)\b|\bsepsis\b"
        ),
        "possible serious infection",
    ),
    RedFlag(
        "abdominal",
        "urgent",
        _p(
            r"\bsevere\s+(?:abdominal|stomach|belly)\s+pain\b"
            r"|\bpain\s+in\s+(?:my\s+)?(?:lower\s+)?right\s+(?:abdomen|side)\b"
        ),
        "severe abdominal pain needs assessment",
    ),
    RedFlag(
        "pregnancy",
        "urgent",
        _p(r"\bpregnan\w*\b.{0,40}\b(?:bleeding|severe\s+pain|no\s+movement)\b"),
        "pregnancy complication",
    ),
    RedFlag(
        "fainting",
        "urgent",
        _p(
            r"\bfaint(?:ed|ing)\b|\bpassed\s+out\b|\bblacked\s+out\b"
            r"|\bdesmaiei\b|\bperdi\s+a\s+consci[eê]ncia\b"
        ),
        "syncope needs assessment",
    ),
)

# Measured thresholds. Values outside these bands warrant escalation regardless
# of how the person describes feeling. Sourced from widely published adult
# emergency thresholds; they are intentionally conservative.
VITAL_LIMITS: dict[str, tuple[float | None, float | None, str, str]] = {
    #  metric            low    high   level        reason
    "spo2": (88.0, None, "emergency", "blood oxygen critically low"),
    "systolic_bp": (80.0, 180.0, "urgent", "blood pressure outside safe range"),
    "diastolic_bp": (50.0, 120.0, "urgent", "blood pressure outside safe range"),
    "heart_rate": (35.0, 150.0, "urgent", "heart rate outside expected range"),
    "glucose": (54.0, 400.0, "emergency", "blood glucose critically abnormal"),
    "body_temperature": (35.0, 40.0, "urgent", "body temperature outside safe range"),
    "respiratory_rate": (8.0, 30.0, "urgent", "respiratory rate outside expected range"),
}

_NEGATION_BEFORE = re.compile(
    r"\b(?:no|not|without|denies|deny|negative\s+for|don't\s+have|"
    r"doesn't\s+have|didn't\s+have|do\s+not\s+have|does\s+not\s+have|"
    r"did\s+not\s+have)\s+(?:any\s+)?$",
    re.I,
)
_HISTORICAL_CONTEXT = re.compile(
    r"\b(?:history\s+of|previously|prior\s+episode|last\s+year|last\s+month|"
    r"last\s+week|\d+\s+(?:years?|months?|weeks?)\s+ago)\b",
    re.I,
)


def _is_noncurrent(text: str, match: re.Match[str]) -> bool:
    """Avoid treating an explicitly denied or historical symptom as current."""
    before = text[max(0, match.start() - 45) : match.start()]
    after = text[match.end() : match.end() + 45]
    return bool(_NEGATION_BEFORE.search(before) or _HISTORICAL_CONTEXT.search(before + after))


def _current_match(pattern: re.Pattern[str], text: str) -> re.Match[str] | None:
    """Return the first current match, skipping only negated history."""
    return next(
        (match for match in pattern.finditer(text) if not _is_noncurrent(text, match)),
        None,
    )


_EMERGENCY_ADVICE = (
    "Call your local emergency number now, or get to an emergency department. "
    "Do not wait to see whether it passes, and do not drive yourself."
)
_URGENT_ADVICE = (
    "Contact a clinician today — an urgent care line, your doctor's office, or "
    "a nurse triage line. If it worsens, treat it as an emergency."
)
_CRISIS_ADVICE = (
    "You deserve support right now. Please contact a crisis line — in Brazil, CVV on 188 "
    "(free, 24h); in the US, call or text 988; elsewhere, findahelpline.com lists local "
    "services. If you are in immediate danger, call your emergency number."
)


def triage_text(text: str) -> TriageResult:
    """Screen free text for red flags."""
    if not text or not text.strip():
        return TriageResult(level="none")

    matched: list[str] = []
    level = "none"
    reasons: list[str] = []
    for flag in RED_FLAGS:
        match = _current_match(flag.pattern, text)
        if match:
            matched.append(flag.name)
            reasons.append(flag.reason)
            if flag.level == "emergency":
                level = "emergency"
            elif level != "emergency":
                level = "urgent"

    if level == "none":
        return TriageResult(level="none")

    if "self-harm" in matched:
        advice = _CRISIS_ADVICE
    else:
        advice = _EMERGENCY_ADVICE if level == "emergency" else _URGENT_ADVICE

    message = (
        f"**This needs attention now — {reasons[0]}.**"
        if level == "emergency"
        else f"**This should be seen today — {reasons[0]}.**"
    )
    return TriageResult(
        level=level,  # type: ignore[arg-type]
        message=message,
        matched=matched,
        advice=advice,
    )


def triage_observations(observations: Iterable[Observation]) -> TriageResult:
    """Screen measured values against emergency thresholds."""
    matched: list[str] = []
    reasons: list[str] = []
    level = "none"

    for obs in observations:
        if not isfinite(obs.value):
            continue
        limits = VITAL_LIMITS.get(obs.metric)
        if limits is None:
            continue
        low, high, flag_level, reason = limits
        breached = (low is not None and obs.value < low) or (high is not None and obs.value > high)
        if not breached:
            continue
        matched.append(f"{obs.metric}={obs.value:g}")
        reasons.append(f"{reason} ({obs.metric} {obs.value:g})")
        if flag_level == "emergency":
            level = "emergency"
        elif level != "emergency":
            level = "urgent"

    if level == "none":
        return TriageResult(level="none")
    return TriageResult(
        level=level,  # type: ignore[arg-type]
        message=f"**A measured value is outside a safe range — {reasons[0]}.**",
        matched=matched,
        advice=_EMERGENCY_ADVICE if level == "emergency" else _URGENT_ADVICE,
    )


def triage(
    text: str = "",
    observations: Iterable[Observation] | None = None,
) -> TriageResult:
    """Full screen over text and measurements; the more severe result wins.

    A device can misread — a watch losing contact reports an implausible SpO₂ —
    so the message names the reading rather than asserting the person is in
    danger, and tells them to confirm it. That keeps the escalation honest
    without suppressing it.
    """
    from_text = triage_text(text)
    from_data = triage_observations(observations or [])

    rank = {"none": 0, "self-care": 1, "routine": 2, "urgent": 3, "emergency": 4}
    worst = from_text if rank[from_text.level] >= rank[from_data.level] else from_data
    if worst.level == "none":
        return worst

    combined = list(dict.fromkeys(from_text.matched + from_data.matched))
    message = worst.message
    if from_data.matched and worst is from_data:
        message += (
            " If you feel well, re-measure to rule out a sensor error — but do not ignore it."
        )
    return TriageResult(
        level=worst.level,
        message=message,
        matched=combined,
        advice=worst.advice,
    )


def triage_markdown(result: TriageResult) -> str:
    """Render a triage result as the block that must lead an answer."""
    if result.level == "none":
        return ""
    return f"{result.message}\n\n{result.advice}"
