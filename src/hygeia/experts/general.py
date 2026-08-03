"""General expert — the fallback, and the "how am I doing?" answer.

It always scores above zero so the cascade can never fall off the end with
nothing. With no model configured it still answers usefully by summarising the
vault; with one, it answers the open-ended questions the specialists cannot
pattern-match, grounded in the same measured context rather than free-floating.
"""

from __future__ import annotations

import re
from typing import Any

from hygeia.experts.base import Expert, ExpertAnswer
from hygeia.llm.prompts import BASE_SYSTEM, data_context
from hygeia.safety.constitution import enforce

_OVERVIEW = re.compile(
    r"\b(?:how\s+am\s+i|how'?s\s+my|overall|summary|summarise|summarize|overview|"
    r"status|doing|going|health\b)",
    re.IGNORECASE,
)


class GeneralExpert(Expert):
    """Open-ended questions and whole-picture summaries."""

    name = "general"
    description = "Overall picture, and anything the specialists do not cover"
    metrics = (
        "resting_heart_rate",
        "hrv",
        "sleep_duration",
        "steps",
        "weight",
        "systolic_bp",
        "glucose",
    )

    def score(self, question: str) -> float:
        # Deliberately low but never zero: this is the safety net, and it should
        # only win when nothing more specific matched.
        return 0.6 if _OVERVIEW.search(question) else 0.15

    def answer(
        self,
        question: str,
        client: Any = None,
        vault: Any = None,
    ) -> ExpertAnswer:
        from hygeia.coach.insights import build as build_insights
        from hygeia.coach.insights import insights_markdown

        store = self._vault(vault)
        stats = store.stats()
        if not stats["observations"]:
            return ExpertAnswer(
                expert=self.name,
                answer=(
                    "Your vault is empty, so there is nothing to reason about yet. "
                    "Start with `hygeia import <export file>` from your phone or watch, "
                    "or log something directly: `hygeia log weight 72.5`."
                ),
                confidence=0.4,
                evidence=["vault contains 0 observations"],
            )

        context = self.context_lines(store)
        insights = build_insights(store, limit=6)

        if _OVERVIEW.search(question) or not (client and client.available):
            lines = [
                f"You have {stats['observations']:,} readings across "
                f"{stats['metrics']} metrics, from {stats['first'][:10]} to "
                f"{stats['last'][:10]}.",
                "",
                insights_markdown(insights),
            ]
            return ExpertAnswer(
                expert=self.name,
                answer="\n".join(lines),
                confidence=0.55,
                evidence=[f"{stats['observations']} observations in the vault"],
                details={"insights": len(insights)},
            )

        prompt = (
            f"Question: {question}\n\n"
            f"The person's current data:\n{data_context(context)}\n\n"
            f"Notable findings:\n"
            + "\n".join(f"- {i.title}: {i.detail}" for i in insights)
            + "\n\nAnswer the question using only this data. If the data does not "
            "support an answer, say so."
        )
        text = client.ask(prompt, system=BASE_SYSTEM, max_tokens=900)
        if not text.strip():
            return ExpertAnswer(
                expert=self.name,
                answer=insights_markdown(insights),
                confidence=0.4,
                evidence=context,
            )

        text, violations = enforce(text)
        return ExpertAnswer(
            expert=self.name,
            answer=text,
            confidence=0.6,
            evidence=context,
            details={"scope_violations": [v.rule for v in violations]},
        )
