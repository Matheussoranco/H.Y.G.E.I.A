"""Daily and weekly briefings — the agent's main recurring product.

A briefing is assembled entirely from the vault and the analysis modules, so it
renders identically with or without an LLM. When a model is configured it is
used for one job only: writing the one-line headline in natural language. If
that call fails, a deterministic headline is used and nothing else changes.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta
from typing import Any

from hygeia.coach import insights as insight_source
from hygeia.coach import plan as plan_source
from hygeia.coach.goals import goals_markdown
from hygeia.coach.goals import review as review_goals
from hygeia.core.metrics import CUMULATIVE_METRICS, format_value, label_for
from hygeia.core.records import Briefing, local_date, local_ts
from hygeia.llm.prompts import COACH_SYSTEM
from hygeia.safety.constitution import enforce, with_disclaimer
from hygeia.vault.timeline import Timeline

logger = logging.getLogger(__name__)

DAILY_METRICS = (
    "steps",
    "resting_heart_rate",
    "hrv",
    "sleep_duration",
    "weight",
    "dietary_energy",
    "protein",
    "glucose",
)


def _headline_fallback(insights: list, metrics: dict[str, float], period: str) -> str:
    """A deterministic headline for when no model is available."""
    if not insights and not metrics:
        return f"No data recorded for this {period}."
    urgent = [i for i in insights if i.severity in {"urgent", "act"}]
    if urgent:
        return urgent[0].title
    watch = [i for i in insights if i.severity == "watch"]
    if watch:
        return watch[0].title
    if insights:
        return insights[0].title
    return f"A quiet {period} — nothing stands out."


def _headline_llm(insights: list, metrics: dict[str, float], period: str, client: Any) -> str:
    """Ask a model for a one-line headline over the already-computed facts."""
    if client is None:
        from hygeia.llm.client import get_client

        client = get_client("fast")
    if not client.available:
        return ""

    facts = [f"{label_for(m)}: {format_value(m, v)}" for m, v in metrics.items()]
    facts += [f"{i.severity}: {i.title} — {i.detail}" for i in insights[:6]]
    prompt = (
        f"Write a single sentence (max 20 words) summarising this {period} for the "
        f"person whose data it is. State the most important thing, plainly. Do not "
        f"add advice, do not invent numbers, do not use a greeting.\n\n" + "\n".join(facts)
    )
    text = client.ask(prompt, system=COACH_SYSTEM, max_tokens=120).strip()
    return text.split("\n")[0][:200]


def _collect(vault: Any, since: datetime, until: datetime) -> dict[str, float]:
    from hygeia.vault.timeline import summarise

    return summarise(vault.observations(since=since, until=until))


def _daily_average(vault: Any, since: datetime, until: datetime) -> dict[str, float]:
    from hygeia.vault.timeline import summarise

    observations = vault.observations(since=since, until=until)
    totals = summarise(observations)
    days: dict[str, set[date]] = {}
    for observation in observations:
        days.setdefault(observation.metric, set()).add(local_date(observation.ts))
    for metric in CUMULATIVE_METRICS:
        if metric in totals:
            totals[metric] /= len(days[metric])
    return totals


def daily(vault: Any = None, on: date | None = None, client: Any = None) -> Briefing:
    """Build the briefing for one day."""
    if vault is None:
        from hygeia.vault.store import get_vault

        vault = get_vault()

    on = on or date.today()
    start = datetime.combine(on, time.min)
    end = start + timedelta(days=1)

    metrics = _collect(vault, start, end)
    insights = insight_source.build(vault, days=28, limit=6)
    recommendations = plan_source.build(vault, days=28, limit=3)

    briefing = Briefing(
        period="day",
        on=on,
        insights=insights,
        recommendations=recommendations,
        metrics={m: v for m, v in metrics.items() if m in DAILY_METRICS},
    )
    briefing.headline = _headline_llm(
        insights, briefing.metrics, "day", client
    ) or _headline_fallback(insights, briefing.metrics, "day")
    briefing.markdown = render(briefing, vault)
    return briefing


def weekly(vault: Any = None, ending: date | None = None, client: Any = None) -> Briefing:
    """Build the briefing for the seven days ending on ``ending``."""
    if vault is None:
        from hygeia.vault.store import get_vault

        vault = get_vault()

    ending = ending or date.today()
    start = datetime.combine(ending - timedelta(days=6), time.min)
    end = datetime.combine(ending, time.max)

    daily_metrics: dict[str, float] = {}
    raw = _daily_average(vault, start, end)
    for metric, value in raw.items():
        if metric in DAILY_METRICS:
            daily_metrics[metric] = value

    insights = insight_source.build(vault, days=28, limit=8)
    recommendations = plan_source.build(vault, days=28, limit=5)

    briefing = Briefing(
        period="week",
        on=ending,
        insights=insights,
        recommendations=recommendations,
        metrics=daily_metrics,
    )
    briefing.headline = _headline_llm(
        insights, daily_metrics, "week", client
    ) or _headline_fallback(insights, daily_metrics, "week")
    briefing.markdown = render(briefing, vault)
    return briefing


def render(briefing: Briefing, vault: Any = None) -> str:
    """Render a briefing to markdown, with the scope check applied."""
    title = (
        f"# Today — {briefing.on.isoformat()}"
        if briefing.period == "day"
        else f"# Week ending {briefing.on.isoformat()}"
    )
    lines = [title, "", f"**{briefing.headline}**", ""]

    if briefing.metrics:
        label = "Daily average" if briefing.period == "week" else "Value"
        lines += ["| Metric | " + label + " |", "|---|---|"]
        for metric, value in briefing.metrics.items():
            lines.append(f"| {label_for(metric)} | {format_value(metric, value)} |")
        lines.append("")
    else:
        lines += ["_No measurements recorded for this period._", ""]

    lines += ["## What stands out", "", insight_source.insights_markdown(briefing.insights), ""]

    goals = review_goals(vault)
    if goals:
        lines += [goals_markdown(goals), ""]

    if briefing.period == "day" and vault is not None:
        events = Timeline(vault).day(briefing.on)
        if events:
            lines += ["## Log", ""]
            lines += [
                f"- `{local_ts(event.ts).strftime('%H:%M')}` **{event.kind}** — {event.summary}"
                for event in events
            ]
            lines.append("")

    lines.append(plan_source.plan_markdown(briefing.recommendations))

    text, violations = enforce("\n".join(lines))
    if violations:
        logger.warning("briefing tripped the scope check: %s", violations)
    return with_disclaimer(text)
