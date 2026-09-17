"""Mixture-of-Experts routing.

Two modes, mirroring I.S.A.A.C.:

* ``single``  — ask the best-scoring expert and return its answer.
* ``cascade`` — walk down the ranking until one returns a usable confidence.
  This is the default, because a keyword score is a guess about *topic*, and
  the expert that scores highest sometimes turns out to have no data.

The triage screen runs before routing, not after. An expert cheerfully
analysing a sleep trend while the user describes chest pain is the failure this
ordering prevents.
"""

from __future__ import annotations

import logging
from typing import Any

from hygeia.experts.base import Expert, ExpertAnswer
from hygeia.experts.general import GeneralExpert
from hygeia.experts.lifestyle import ActivityExpert, NutritionExpert, SleepExpert
from hygeia.experts.medication import MedicationExpert
from hygeia.experts.vitals import LabsExpert, VitalsExpert

logger = logging.getLogger(__name__)

_PANEL: tuple[Expert, ...] = (
    VitalsExpert(),
    SleepExpert(),
    ActivityExpert(),
    NutritionExpert(),
    LabsExpert(),
    MedicationExpert(),
    GeneralExpert(),
)

CONFIDENCE_FLOOR = 0.35
"""Below this an answer is treated as "could not help" and the cascade moves on."""


def get_experts() -> tuple[Expert, ...]:
    """The expert panel."""
    return _PANEL


def route(question: str, task_kind: str = "ask") -> list[tuple[Expert, float]]:
    """Rank experts by symbolic fitness, with a conservative learned tie-break."""
    ranked = [(expert, expert.score(question)) for expert in _PANEL]
    ranked = [(expert, score) for expert, score in ranked if score > 0]
    try:
        from hygeia.meta import get_meta_learner

        learned = get_meta_learner().stats().get("by_task", {}).get(task_kind, {})
    except Exception as exc:
        logger.debug("meta routing unavailable: %s", exc)
        learned = {}

    def key(pair: tuple[Expert, float]) -> tuple[float, float]:
        expert, score = pair
        history = learned.get(f"cycle:{expert.name}", {})
        # Do not let one lucky cycle override the symbolic topic score.
        prior = history.get("win_rate", 0.0) if history.get("n", 0) >= 3 else 0.0
        return -score, -prior

    ranked.sort(key=key)
    return ranked


def answer(
    question: str,
    mode: str = "cascade",
    client: Any = None,
    vault: Any = None,
    screen: bool = True,
) -> ExpertAnswer:
    """Answer a question through the panel, triaging first.

    ``screen=False`` skips the red-flag check; it exists only for callers that
    have already triaged (the graph does), never as a convenience.
    """
    if screen:
        from hygeia.safety.triage import triage, triage_markdown

        result = triage(question)
        if result.blocking():
            return ExpertAnswer(
                expert="triage",
                answer=triage_markdown(result),
                confidence=1.0,
                evidence=result.matched,
                details={"triage": result.level},
            )

    # The dosing refusal is a scope rule, so it is checked here rather than
    # left to whichever expert happens to win the keyword ranking. Asking
    # "how much metformin should I take?" names no routing keyword at all.
    from hygeia.safety.constitution import DOSING_DECLINE, is_dosing_question

    if is_dosing_question(question):
        return ExpertAnswer(
            expert="medication",
            answer=DOSING_DECLINE,
            confidence=0.9,
            evidence=["dosing questions are out of scope by design"],
            details={"declined": "dosing"},
        )

    ranked = route(question)
    if not ranked:
        ranked = [(_PANEL[-1], 0.1)]

    if mode == "single":
        expert, _score = ranked[0]
        return expert.answer(question, client, vault)

    from hygeia.safety.constitution import enforce as _enforce_scope

    attempted: list[str] = []
    best = ExpertAnswer(expert="none")
    for expert, _score in ranked:
        attempted.append(expert.name)
        try:
            candidate = expert.answer(question, client, vault)
        except Exception as exc:
            logger.warning("expert %s failed: %s", expert.name, exc)
            continue
        # Scope boundary applies to every expert — vitals, sleep, activity,
        # nutrition, labs, medication — not just briefing/general. Enforce
        # centrally so no expert can bypass it by forgetting the call.
        try:
            checked, scope_violations = _enforce_scope(candidate.answer)
            if scope_violations:
                candidate.answer = checked
                prior = candidate.details.get("scope_violations", [])
                candidate.details["scope_violations"] = sorted(
                    set(prior) | {v.rule for v in scope_violations}
                )
        except Exception as exc:
            logger.warning("scope enforcement failed for %s: %s", expert.name, exc)
        if candidate.confidence > best.confidence:
            best = candidate
        if candidate.confidence >= CONFIDENCE_FLOOR and candidate.answer.strip():
            candidate.details.setdefault("attempted", attempted)
            return candidate

    best.details.setdefault("attempted", attempted)
    if not best.answer.strip():
        best.answer = (
            "I could not answer that from your data. Try importing more history "
            "(`hygeia import <file>`), or ask about a specific metric such as sleep, "
            "resting heart rate, weight or a lab result."
        )
    return best
