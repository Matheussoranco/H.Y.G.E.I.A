"""Goals — targets measured against real data, not self-report.

A goal here is always tied to a canonical metric, so progress is computed from
the vault rather than asked about. If a metric has no data, the goal reports
that honestly instead of showing 0%: "no data" and "no progress" are different
states and conflating them is discouraging for no reason.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from hygeia.analysis.stats import median
from hygeia.analysis.trends import daily_series
from hygeia.core.metrics import canonical_metric, format_value, label_for, spec_for
from hygeia.core.records import Goal


@dataclass
class Progress:
    """Where a goal currently stands."""

    goal: Goal
    current: float | None = None
    fraction: float = 0.0
    on_track: bool | None = None
    days_left: int | None = None
    summary: str = ""

    def has_data(self) -> bool:
        return self.current is not None


def suggest_direction(metric: str, target: float, baseline: float | None) -> str:
    """Infer whether a goal means going up, down, or holding steady."""
    if baseline is not None:
        if target > baseline * 1.02:
            return "increase"
        if target < baseline * 0.98:
            return "decrease"
        return "maintain"
    spec = spec_for(metric)
    if spec and spec.direction == "higher_better":
        return "increase"
    if spec and spec.direction == "lower_better":
        return "decrease"
    return "maintain"


def create(
    metric: str,
    target: float,
    by: date | None = None,
    vault: Any = None,
    note: str = "",
) -> Goal:
    """Create a goal, seeding its baseline from the last four weeks of data."""
    if vault is None:
        from hygeia.vault.store import get_vault

        vault = get_vault()

    canonical = canonical_metric(metric) or metric
    recent = vault.observations(metric=canonical, since=datetime.now() - timedelta(days=28))
    series = daily_series(recent)
    baseline = median(list(series.values())) if series else None

    goal = Goal(
        metric=canonical,
        target=target,
        direction=suggest_direction(canonical, target, baseline),  # type: ignore[arg-type]
        by=by,
        baseline=baseline,
        note=note,
    )
    vault.add_goal(goal)
    return goal


def progress(goal: Goal, vault: Any = None, window_days: int = 7) -> Progress:
    """Measure a goal against the most recent ``window_days`` of data."""
    if vault is None:
        from hygeia.vault.store import get_vault

        vault = get_vault()

    report = Progress(goal=goal)
    if goal.by:
        report.days_left = (goal.by - date.today()).days

    recent = vault.observations(
        metric=goal.metric, since=datetime.now() - timedelta(days=window_days)
    )
    series = daily_series(recent)
    if not series:
        report.summary = (
            f"{label_for(goal.metric)}: no data in the last {window_days} days, "
            f"so progress cannot be measured."
        )
        return report

    report.current = median(list(series.values()))
    report.fraction = goal.progress(report.current)

    if goal.direction == "maintain":
        report.on_track = abs(report.current - goal.target) <= 0.05 * max(abs(goal.target), 1.0)
    elif goal.direction == "increase":
        report.on_track = report.current >= goal.target
    else:
        report.on_track = report.current <= goal.target

    # Partial credit while still moving the right way.
    if not report.on_track and report.fraction >= 0.5:
        report.on_track = None

    report.summary = (
        f"{label_for(goal.metric)}: now {format_value(goal.metric, report.current)}, "
        f"target {format_value(goal.metric, goal.target)}"
    )
    if goal.baseline is not None:
        report.summary += f" (from {format_value(goal.metric, goal.baseline)})"
    report.summary += f" — {report.fraction:.0%} of the way"
    if report.days_left is not None:
        report.summary += (
            f", {report.days_left} day(s) left"
            if report.days_left >= 0
            else f", {abs(report.days_left)} day(s) past the date"
        )
    return report


def review(vault: Any = None, window_days: int = 7) -> list[Progress]:
    """Progress on every active goal."""
    if vault is None:
        from hygeia.vault.store import get_vault

        vault = get_vault()
    return [progress(goal, vault, window_days) for goal in vault.goals(active_only=True)]


def goals_markdown(reports: list[Progress]) -> str:
    """Render goal progress."""
    if not reports:
        return "_No active goals. `hygeia goals add <metric> <target>` starts one._"

    lines = ["## Goals", ""]
    for report in reports:
        if not report.has_data():
            mark = "…"
        elif report.on_track is True:
            mark = "✅"
        elif report.on_track is None:
            mark = "🔸"
        else:
            mark = "⬜"
        lines.append(f"- {mark} {report.summary}")
    return "\n".join(lines)
