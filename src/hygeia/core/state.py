"""HygeiaState — the data contract circulating through the cognitive graph.

Messages are plain ``{"role": ..., "content": ...}`` dicts so the core has no
langchain dependency; the same state dict drives both the LangGraph build and
the sequential fallback pipeline in :mod:`hygeia.core.graph`.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, TypedDict

from hygeia.core.records import (
    Basket,
    Briefing,
    Insight,
    Observation,
    Recommendation,
    TriageResult,
)

# ---------------------------------------------------------------------------
# Reducers (typing metadata LangGraph understands; harmless without it)
# ---------------------------------------------------------------------------


def _append(left: list[Any], right: list[Any]) -> list[Any]:
    """Append-only merge."""
    return list(left) + list(right)


def _replace(left: Any, right: Any) -> Any:
    """Latest-wins merge."""
    return right


Mode = Literal["ask", "briefing", "review", "shop"]

APPEND_KEYS = frozenset({"messages", "errors", "observations", "insights", "recommendations"})
"""Keys the sequential pipeline extends rather than overwrites."""


class HygeiaState(TypedDict, total=False):
    """Root state schema for the H.Y.G.E.I.A. cognitive graph."""

    messages: Annotated[list[dict[str, str]], _append]
    question: Annotated[str, _replace]
    mode: Annotated[Mode, _replace]
    phase: Annotated[str, _replace]
    iteration: Annotated[int, _replace]
    errors: Annotated[list[str], _append]

    # ── Safety gate (always runs first) ─────────────────────────────────────
    triage: Annotated[TriageResult | None, _replace]

    # ── Data window loaded from the vault ───────────────────────────────────
    observations: Annotated[list[Observation], _append]
    window_days: Annotated[int, _replace]

    # ── Derived understanding ───────────────────────────────────────────────
    insights: Annotated[list[Insight], _append]
    recommendations: Annotated[list[Recommendation], _append]
    briefing: Annotated[Briefing | None, _replace]

    # ── Procurement ─────────────────────────────────────────────────────────
    basket: Annotated[Basket | None, _replace]

    # ── Direct answer ───────────────────────────────────────────────────────
    answer: Annotated[str, _replace]
    answer_expert: Annotated[str, _replace]


def make_initial_state(
    question: str = "",
    mode: Mode | str = "ask",
    window_days: int = 28,
) -> HygeiaState:
    """Return a fully-initialised blank state for a new cognitive cycle."""
    return HygeiaState(
        messages=[],
        question=question,
        mode=mode,  # type: ignore[typeddict-item]
        phase="init",
        iteration=0,
        errors=[],
        triage=None,
        observations=[],
        window_days=window_days,
        insights=[],
        recommendations=[],
        briefing=None,
        basket=None,
        answer="",
        answer_expert="",
    )
