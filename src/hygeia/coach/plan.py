"""Recommendations — small, specific, and traceable to a measurement.

Each rule below fires only when the user's own data meets its condition, and
each carries an ``evidence_level`` describing how good the *general* evidence
for the advice is, separately from how strong the *personal* signal is. Those
are different claims and blurring them is how wellness advice becomes noise:
"your sleep is short" is a fact about you; "short sleep raises blood pressure"
is a fact about populations.

Nothing here is medical treatment. The rules cover sleep, movement, food and
measurement habits — the things a person can change without a prescription.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from hygeia.analysis.stats import median
from hygeia.analysis.trends import daily_series, trend
from hygeia.core.metrics import format_value
from hygeia.core.records import Recommendation

logger = logging.getLogger(__name__)


@dataclass
class Context:
    """The data a rule needs, loaded once and shared by all of them."""

    vault: Any
    days: int = 28
    medians: dict[str, float] = None  # type: ignore[assignment]
    counts: dict[str, int] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.medians is None:
            self.medians = {}
        if self.counts is None:
            self.counts = {}

    def value(self, metric: str) -> float | None:
        return self.medians.get(metric)

    def has(self, metric: str, minimum: int = 3) -> bool:
        return self.counts.get(metric, 0) >= minimum


def load_context(vault: Any = None, days: int = 28) -> Context:
    """Load daily medians and sample counts for every metric in the vault."""
    if vault is None:
        from hygeia.vault.store import get_vault

        vault = get_vault()

    context = Context(vault=vault, days=days)
    since = datetime.now() - timedelta(days=days)
    for metric in vault.metrics():
        series = daily_series(vault.observations(metric=metric, since=since))
        if series:
            context.medians[metric] = median(list(series.values()))
            context.counts[metric] = len(series)
    return context


Rule = Callable[[Context], Recommendation | None]


def _rec(
    title: str,
    rationale: str,
    actions: list[str],
    category: str,
    evidence_level: str,
    effort: str = "low",
    expected: str = "",
) -> Recommendation:
    return Recommendation(
        title=title,
        rationale=rationale,
        actions=actions,
        category=category,
        evidence_level=evidence_level,  # type: ignore[arg-type]
        effort=effort,  # type: ignore[arg-type]
        expected_effect=expected,
    )


# ── Rules ──────────────────────────────────────────────────────────────────


def rule_short_sleep(context: Context) -> Recommendation | None:
    hours = context.value("sleep_duration")
    if hours is None or not context.has("sleep_duration", 5) or hours >= 7.0:
        return None
    return _rec(
        "Protect an extra 30 minutes of sleep",
        f"Your typical night is {hours:.1f} h over the last {context.days} days, below "
        f"the 7–9 h adult range. Short sleep is one of the few inputs that moves "
        f"almost every other metric here.",
        [
            "Set a fixed lights-out time and work backwards from your wake time.",
            "Move the last caffeine of the day to at least 8 hours before bed.",
            "Put screens out of the bedroom for the last 30 minutes.",
        ],
        "sleep",
        "strong",
        "medium",
        "Most people see resting heart rate fall and HRV rise within two weeks.",
    )


def rule_low_activity(context: Context) -> Recommendation | None:
    steps = context.value("steps")
    if steps is None or not context.has("steps", 5) or steps >= 7000:
        return None
    return _rec(
        "Add one short walk a day",
        f"You average {steps:,.0f} steps a day. The largest mortality benefit in the "
        f"step-count literature comes from moving off the bottom of the range, not "
        f"from reaching 10,000.",
        [
            "Add a 10–15 minute walk after your largest meal.",
            "Take a walking call once a day.",
        ],
        "activity",
        "strong",
        "low",
        "Every additional ~1,000 daily steps is associated with lower all-cause mortality.",
    )


def rule_rising_resting_hr(context: Context) -> Recommendation | None:
    if not context.has("resting_heart_rate", 10):
        return None
    result = trend(
        context.vault.observations(
            metric="resting_heart_rate",
            since=datetime.now() - timedelta(days=context.days),
        ),
        "resting_heart_rate",
    )
    if result.direction != "rising" or result.change_pct < 5:
        return None
    return _rec(
        "Treat this week as a recovery week",
        f"{result.summary} A sustained rise in resting heart rate usually means "
        f"accumulated fatigue, illness, alcohol, or poor sleep — not fitness loss.",
        [
            "Keep training easy for 3–5 days and watch whether it settles.",
            "Check sleep and alcohol over the same period for an explanation.",
            "If it stays elevated for two weeks with no obvious cause, mention it "
            "at your next appointment.",
        ],
        "activity",
        "moderate",
        "low",
        "Resting heart rate usually returns to baseline within a week once the cause is removed.",
    )


def rule_elevated_bp(context: Context) -> Recommendation | None:
    systolic = context.value("systolic_bp")
    if systolic is None or not context.has("systolic_bp", 3) or systolic < 130:
        return None
    return _rec(
        "Take your blood pressure properly, then take it to a clinician",
        f"Your readings average {systolic:.0f} mmHg systolic. Home readings are often "
        f"inflated by technique, so the first step is measuring correctly — not "
        f"concluding anything.",
        [
            "Measure seated, back supported, feet flat, arm at heart height, after "
            "5 minutes of rest — twice each morning and evening for 7 days.",
            "Record every reading here so the average is based on real data.",
            "Bring that 7-day average to a clinician; do not change any medication on your own.",
        ],
        "medical",
        "strong",
        "low",
        "A correct 7-day home average is what guidelines ask for to assess blood pressure.",
    )


def rule_low_protein(context: Context) -> Recommendation | None:
    from hygeia.nutrition.targets import daily_targets

    protein = context.value("protein")
    if protein is None or not context.has("protein", 5):
        return None
    target = daily_targets().protein_g
    if protein >= 0.8 * target:
        return None
    return _rec(
        "Anchor each meal with a protein source",
        f"You average {protein:.0f} g of protein a day against a {target:.0f} g target "
        f"for your bodyweight and activity. Protein is the macronutrient most often "
        f"short when people are eating less.",
        [
            f"Aim for roughly {target / 3:.0f} g per meal — eggs, yoghurt, legumes, fish or meat.",
            "Keep a default high-protein breakfast so one meal never depends on planning.",
        ],
        "nutrition",
        "moderate",
        "low",
        "Adequate protein protects lean mass, especially in a calorie deficit.",
    )


def rule_high_sodium(context: Context) -> Recommendation | None:
    from hygeia.nutrition.targets import SODIUM_LIMIT_MG

    sodium = context.value("sodium")
    if sodium is None or not context.has("sodium", 5) or sodium <= SODIUM_LIMIT_MG * 1.2:
        return None
    return _rec(
        "Cut the biggest sodium sources, not the salt shaker",
        f"You average {sodium:,.0f} mg of sodium a day against {SODIUM_LIMIT_MG:,.0f} mg "
        f"guidance. Most dietary sodium comes from processed food, not from salting "
        f"at the table.",
        [
            "Swap one processed meal a day for something you cooked.",
            "Check labels on bread, sauces and cured meat — the usual culprits.",
        ],
        "nutrition",
        "moderate",
        "medium",
        "Lower sodium intake modestly reduces blood pressure, more so if it is elevated.",
    )


def rule_post_meal_glucose(context: Context) -> Recommendation | None:
    glucose = context.value("glucose")
    if glucose is None or not context.has("glucose", 10) or glucose < 110:
        return None
    return _rec(
        "Walk for 10 minutes after your largest meal",
        f"Your glucose readings average {glucose:.0f} mg/dL. Light movement after "
        f"eating is one of the few interventions that reliably blunts the post-meal rise.",
        [
            "Walk for 10–15 minutes starting within 30 minutes of your biggest meal.",
            "Bring your glucose data to a clinician if the average keeps climbing.",
        ],
        "activity",
        "moderate",
        "low",
        "Post-meal walking measurably lowers the glucose peak in most people.",
    )


def rule_missing_measurement(context: Context) -> Recommendation | None:
    """Suggest starting a measurement only when its absence limits the rest."""
    if context.has("weight", 2) or context.has("steps", 3):
        return None
    return _rec(
        "Give HYGEIA something to work with",
        "There is very little data in the vault, so nothing here can distinguish a "
        "trend from a coincidence.",
        [
            "Import an export from your phone or watch: `hygeia import <file>`.",
            "Log a weight and a meal to start a baseline.",
        ],
        "general",
        "self-data",
        "low",
        "Most analysis in HYGEIA needs about two weeks of data to say anything useful.",
    )


RULES: tuple[Rule, ...] = (
    rule_short_sleep,
    rule_rising_resting_hr,
    rule_elevated_bp,
    rule_low_activity,
    rule_low_protein,
    rule_high_sodium,
    rule_post_meal_glucose,
    rule_missing_measurement,
)


def build(vault: Any = None, days: int = 28, limit: int = 5) -> list[Recommendation]:
    """Run every rule against the data and return what fired."""
    context = load_context(vault, days)
    out: list[Recommendation] = []
    for rule in RULES:
        try:
            recommendation = rule(context)
        except Exception as exc:
            logger.warning("recommendation rule %s failed: %s", rule.__name__, exc)
            continue
        if recommendation is not None:
            out.append(recommendation)

    strength = {"strong": 0, "moderate": 1, "limited": 2, "self-data": 3, "expert-opinion": 4}
    effort = {"low": 0, "medium": 1, "high": 2}
    out.sort(key=lambda r: (strength.get(r.evidence_level, 5), effort.get(r.effort, 3)))
    return out[:limit]


def plan_markdown(recommendations: list[Recommendation]) -> str:
    """Render a plan with its evidence tags visible."""
    if not recommendations:
        return "_No changes suggested — nothing in the data calls for one right now._"

    lines = ["## What to do about it", ""]
    for index, rec in enumerate(recommendations, 1):
        lines.append(f"### {index}. {rec.title}")
        lines.append("")
        lines.append(rec.rationale)
        lines.append("")
        for action in rec.actions:
            lines.append(f"- {action}")
        lines.append("")
        lines.append(
            f"_Evidence: {rec.evidence_level} · effort: {rec.effort}_"
            + (f" · {rec.expected_effect}" if rec.expected_effect else "")
        )
        lines.append("")
    return "\n".join(lines).rstrip()


def summarise_values(context: Context, metrics: tuple[str, ...]) -> list[str]:
    """Plain lines describing current typical values, for prompts and briefings."""
    out: list[str] = []
    for metric in metrics:
        value = context.value(metric)
        if value is not None:
            out.append(
                f"{metric}: {format_value(metric, value)} "
                f"(median of {context.counts.get(metric, 0)} days)"
            )
    return out
