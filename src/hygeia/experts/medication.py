"""Medication expert — adherence, refills and interaction questions.

Stays firmly on the logistics side of medication: what you are taking, whether
you took it, when it runs out, and what to ask a pharmacist. Dosing questions
are answered by declining and redirecting, which is the correct answer rather
than a limitation.
"""

from __future__ import annotations

import re
from typing import Any

from hygeia.experts.base import Expert, ExpertAnswer, keyword_score
from hygeia.safety.constitution import DOSING_DECLINE, is_dosing_question
from hygeia.safety.constitution import enforce as _enforce_scope

_DOSING_QUESTION = re.compile(
    r"\b(?:how\s+much|what\s+dose|dosage|should\s+i\s+(?:take|stop|start|increase|decrease)|"
    r"can\s+i\s+(?:stop|double|skip))\b",
    re.IGNORECASE,
)


class MedicationExpert(Expert):
    """Medications and supplements: adherence, refills, interaction flags."""

    name = "medication"
    description = "Medication adherence, refill timing, and interaction flagging"
    metrics = ()

    KEYWORDS = [
        "medication",
        "medicine",
        "med",
        "meds",
        "pill",
        "tablet",
        "capsule",
        "dose",
        "prescription",
        "refill",
        "pharmacy",
        "supplement",
        "vitamin",
        "interaction",
        "adherence",
        "remedio",
        "remédio",
    ]

    def score(self, question: str) -> float:
        return keyword_score(question, self.KEYWORDS, per_hit=0.3)

    def answer(
        self,
        question: str,
        client: Any = None,
        vault: Any = None,
    ) -> ExpertAnswer:
        from hygeia.meds.interactions import check_vault, interactions_markdown
        from hygeia.meds.schedule import review

        store = self._vault(vault)

        if is_dosing_question(question) or _DOSING_QUESTION.search(question):
            return ExpertAnswer(
                expert=self.name,
                answer=DOSING_DECLINE,
                confidence=0.9,
                evidence=["dosing questions are out of scope by design"],
                details={"declined": "dosing"},
            )

        medications = store.medications(active_only=True)
        if not medications:
            return ExpertAnswer(
                expert=self.name,
                answer=(
                    "No medications are recorded. Add one with "
                    "`hygeia meds add <name> --dose 500 --at 08:00 --at 20:00` to track "
                    "adherence and refills."
                ),
                confidence=0.3,
            )

        summary = review(store)
        lines = [f"You have {len(medications)} active medication(s).", ""]

        for report in summary["adherence"]:
            if report.expected:
                lines.append(f"- {report.summary}")
        for forecast in summary["refills"]:
            if forecast.days_left is not None:
                lines.append(f"- {forecast.summary}")

        due = summary["due_today"]
        if due:
            pending = ", ".join(
                f"{d.name} at {d.at}{' (overdue)' if d.overdue else ''}" for d in due
            )
            lines += ["", f"**Still due today:** {pending}"]

        if "interaction" in question.lower() or len(medications) > 1:
            flags = check_vault(store)
            lines += ["", interactions_markdown(flags)]

        text, scope_violations = _enforce_scope("\n".join(lines))
        details: dict = {"medications": len(medications)}
        if scope_violations:
            details["scope_violations"] = sorted({v.rule for v in scope_violations})
        return ExpertAnswer(
            expert=self.name,
            answer=text,
            confidence=0.75,
            evidence=[f"{len(medications)} active medications tracked"],
            details=details,
        )
