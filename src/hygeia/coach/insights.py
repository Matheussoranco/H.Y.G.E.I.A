"""Turn analysis output into insights a person can read.

Symbolic first: trends, anomalies and reference breaches already carry their
own numbers, so the insight text is generated from them directly and works with
no model at all. An LLM, when configured, is used only to *rewrite* those
insights more naturally — never to invent one, because a fabricated health
finding is the worst output this system could produce.
"""

from __future__ import annotations

import logging
from datetime import datetime
from functools import partial
from typing import Any

from hygeia.analysis.anomaly import scan as scan_anomalies
from hygeia.analysis.trends import trends_for
from hygeia.core.metrics import format_value, label_for
from hygeia.core.records import Insight, local_date

logger = logging.getLogger(__name__)

# Metrics whose movement is worth surfacing unprompted, in priority order.
HEADLINE_METRICS = (
    "resting_heart_rate",
    "hrv",
    "sleep_duration",
    "sleep_efficiency",
    "weight",
    "systolic_bp",
    "diastolic_bp",
    "glucose",
    "steps",
    "spo2",
    "vo2max",
)


def from_trends(vault: Any = None, days: int | None = None, limit: int = 6) -> list[Insight]:
    """Insights for metrics that moved materially."""
    out: list[Insight] = []
    for trend in trends_for(vault, metrics=HEADLINE_METRICS, window_days=days):
        if not trend.material():
            continue
        if trend.better is True:
            severity = "info"
        elif trend.better is False:
            severity = "watch"
        else:
            severity = "info"
        out.append(
            Insight(
                title=f"{label_for(trend.metric)} {trend.direction}",
                detail=trend.summary,
                metric=trend.metric,
                severity=severity,  # type: ignore[arg-type]
                evidence=list(trend.evidence),
                confidence=0.7 if trend.n_days >= 14 else 0.5,
                tags=["trend"],
            )
        )
    return out[:limit]


def from_anomalies(vault: Any = None, days: int | None = None, limit: int = 6) -> list[Insight]:
    """Insights for unusual days and out-of-range latest values."""
    found = scan_anomalies(vault, days=days)
    out: list[Insight] = []

    for anomaly in found["personal"][:limit]:
        out.append(
            Insight(
                title=f"Unusual {label_for(anomaly.metric)}",
                detail=anomaly.summary,
                metric=anomaly.metric,
                severity="act" if anomaly.severity == "act" else "watch",
                evidence=list(anomaly.evidence),
                confidence=0.6,
                tags=["anomaly"],
            )
        )

    for breach in found["reference"][:limit]:
        # 'borderline' is genuinely common and rarely actionable on its own;
        # reporting it as 'watch' would cry wolf.
        severity = "watch" if breach.status in {"low", "high"} else "info"
        out.append(
            Insight(
                title=f"{label_for(breach.metric)} outside the usual range",
                detail=breach.message,
                metric=breach.metric,
                severity=severity,  # type: ignore[arg-type]
                evidence=[f"latest reading on {breach.on.isoformat() if breach.on else '—'}"],
                confidence=0.8,
                tags=["reference"],
            )
        )
    return out


def from_medications(vault: Any = None) -> list[Insight]:
    """Adherence and refill insights."""
    from hygeia.meds.schedule import review

    if vault is None:
        from hygeia.vault.store import get_vault

        vault = get_vault()

    out: list[Insight] = []
    summary = review(vault)
    for report in summary["adherence"]:
        if report.expected and not report.good():
            out.append(
                Insight(
                    title=f"{report.name} adherence is {report.rate:.0%}",
                    detail=(
                        f"{report.summary}. Missed doses make every other number here "
                        f"harder to interpret."
                    ),
                    severity="watch",
                    evidence=[report.summary],
                    confidence=0.9,
                    tags=["medication"],
                )
            )
    for forecast in summary["refills"]:
        if forecast.reorder_now:
            out.append(
                Insight(
                    title=f"{forecast.name} is running out",
                    detail=forecast.summary,
                    severity="act",
                    evidence=[forecast.summary],
                    confidence=0.9,
                    tags=["medication", "refill"],
                )
            )
    return out


def from_nutrition(vault: Any = None, days: int = 7) -> list[Insight]:
    """Insights from logged meals against targets."""
    from datetime import timedelta

    from hygeia.nutrition.targets import compare, daily_targets

    if vault is None:
        from hygeia.vault.store import get_vault

        vault = get_vault()

    meals = vault.meals(since=datetime.now() - timedelta(days=days))
    if not meals:
        return []
    logged_days = {local_date(meal.ts) for meal in meals}
    if not logged_days:
        return []

    totals: dict[str, float] = {}
    for meal in meals:
        for key, value in meal.totals().items():
            totals[key] = totals.get(key, 0.0) + value
    daily = {key: value / len(logged_days) for key, value in totals.items()}

    out: list[Insight] = []
    for gap in compare(daily, daily_targets()):
        if gap.short() and gap.nutrient in {"protein", "fibre"}:
            out.append(
                Insight(
                    title=f"{gap.nutrient.capitalize()} is running below target",
                    detail=gap.describe(),
                    severity="watch",
                    evidence=[f"averaged over {len(logged_days)} logged day(s)"],
                    confidence=0.6 if len(logged_days) >= 5 else 0.4,
                    tags=["nutrition"],
                )
            )
        elif gap.nutrient == "sodium" and gap.over():
            out.append(
                Insight(
                    title="Sodium is above the guidance limit",
                    detail=gap.describe(),
                    severity="watch",
                    evidence=[f"averaged over {len(logged_days)} logged day(s)"],
                    confidence=0.6,
                    tags=["nutrition"],
                )
            )
    return out


_SEVERITY_RANK = {"urgent": 0, "act": 1, "watch": 2, "info": 3}


def build(vault: Any = None, days: int | None = None, limit: int = 10) -> list[Insight]:
    """Collect every insight source, most serious first."""
    if vault is None:
        from hygeia.vault.store import get_vault

        vault = get_vault()

    producers = (
        partial(from_trends, vault, days),
        partial(from_anomalies, vault, days),
        partial(from_medications, vault),
        partial(from_nutrition, vault),
    )

    insights: list[Insight] = []
    for produce in producers:
        try:
            insights += produce()
        except Exception as exc:
            logger.warning("insight source %s failed: %s", produce.func.__name__, exc)

    insights.sort(key=lambda i: (_SEVERITY_RANK.get(i.severity, 3), -i.confidence))
    return insights[:limit]


def insights_markdown(insights: list[Insight]) -> str:
    """Render insights grouped by how much attention each deserves."""
    if not insights:
        return "_Nothing stands out in the current data._"

    icons = {"urgent": "🚨", "act": "❗", "watch": "👀", "info": "•"}
    lines: list[str] = []
    for insight in insights:
        icon = icons.get(insight.severity, "•")
        lines.append(f"- {icon} **{insight.title}** — {insight.detail}")
        # Several sources build their detail *from* the evidence line, so
        # printing both verbatim reads as a stutter. Nest it as a sub-bullet
        # only when it actually adds something.
        first = insight.evidence[0] if insight.evidence else ""
        if first and first not in insight.detail:
            lines.append(f"  - _{first}_")
    return "\n".join(lines)


def latest_values(vault: Any = None, metrics: tuple[str, ...] = HEADLINE_METRICS) -> dict[str, str]:
    """Most recent value per headline metric, formatted for display."""
    if vault is None:
        from hygeia.vault.store import get_vault

        vault = get_vault()
    out: dict[str, str] = {}
    for metric in metrics:
        latest = vault.latest(metric)
        if latest is not None:
            out[label_for(metric)] = format_value(metric, latest.value)
    return out
