"""Expert protocol — cheap symbolic routing scores, honest confidences.

``score()`` must be pure keyword/regex heuristics (no LLM, no vault query, no
network) so the router can rank every expert in microseconds; ``answer()`` may
read the vault, run analysis, or call a model, and reports a confidence the
router can act on.

An expert that cannot help returns ``confidence=0.0`` rather than a plausible
guess. In a health assistant that distinction is the whole game: a confident
wrong answer about a lab value is worse than no answer.
"""

from __future__ import annotations

import abc
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from hygeia.llm.client import LLMClient


@dataclass
class ExpertAnswer:
    """One expert's attempt at a question."""

    expert: str
    answer: str = ""
    confidence: float = 0.0
    evidence: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)

    def ok(self) -> bool:
        return self.confidence > 0.0 and bool(self.answer.strip())


class Expert(abc.ABC):
    """A specialist with a can-handle estimate and an answer path."""

    name: str = "base"
    description: str = ""
    metrics: tuple[str, ...] = ()
    """Canonical metrics this expert reasons about."""

    @abc.abstractmethod
    def score(self, question: str) -> float:
        """0..1 symbolic estimate of fitness for this question. No LLM, no I/O."""

    @abc.abstractmethod
    def answer(
        self,
        question: str,
        client: LLMClient | None = None,
        vault: Any = None,
    ) -> ExpertAnswer:
        """Attempt the question; confidence 0.0 means 'could not help'."""

    # ── Shared helpers ──────────────────────────────────────────────────────

    @staticmethod
    def _vault(vault: Any = None) -> Any:
        if vault is not None:
            return vault
        from hygeia.vault.store import get_vault

        return get_vault()

    def context_lines(self, vault: Any = None, days: int = 28) -> list[str]:
        """Current typical values for this expert's metrics, as prompt lines."""
        from hygeia.coach.plan import load_context, summarise_values

        return summarise_values(load_context(self._vault(vault), days), self.metrics)


def keyword_score(
    question: str,
    keywords: list[str],
    base: float = 0.0,
    per_hit: float = 0.25,
    cap: float = 0.95,
) -> float:
    """Simple additive keyword heuristic shared by the concrete experts."""
    text = question.lower()
    hits = sum(1 for kw in keywords if kw in text)
    return min(base + per_hit * hits, cap)


def metric_report(metric: str, vault: Any = None, days: int = 28) -> tuple[str, list[str], float]:
    """Describe one metric from the vault: ``(prose, evidence, confidence)``.

    This is the shape almost every expert answer takes — latest value, how it
    compares to the reference range, and which way it is moving — so it lives
    here rather than being reimplemented six times with six subtly different
    caveats.
    """
    from datetime import datetime, timedelta

    from hygeia.analysis.reference import evaluate
    from hygeia.analysis.trends import trend
    from hygeia.core.metrics import format_value, label_for
    from hygeia.core.records import local_date

    if vault is None:
        from hygeia.vault.store import get_vault

        vault = get_vault()

    latest = vault.latest(metric)
    if latest is None:
        return (
            f"There is no {label_for(metric).lower()} data in your vault yet.",
            [],
            0.0,
        )

    observations = vault.observations(metric=metric, since=datetime.now() - timedelta(days=days))
    result = trend(observations, metric, window_days=days)
    assessment = evaluate(metric, latest.value, unit=latest.unit)

    parts = [
        f"Your most recent {label_for(metric).lower()} is "
        f"{format_value(metric, latest.value)} "
        f"({local_date(latest.ts).isoformat()}, from {latest.source})."
    ]
    if assessment.status != "unknown":
        parts.append(f"That is {assessment.message}.")
    parts.append(result.summary)

    evidence = [f"{len(observations)} readings in the last {days} days", *result.evidence]
    confidence = 0.75 if result.material() else (0.6 if result.n_days >= 7 else 0.45)
    return " ".join(parts), evidence, confidence
