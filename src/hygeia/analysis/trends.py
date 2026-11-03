"""Trend detection — is this metric actually moving, or is it just noise?

The hard part of personal health data is not computing a slope; it is refusing
to report one when the data cannot support it. Three guards apply:

* **Daily aggregation first.** Comparing raw samples conflates "measured more
  often" with "changed". Everything collapses to one value per day, summed or
  averaged according to the metric's nature.
* **A minimum sample count.** Below ``settings.analysis.min_points_for_trend``
  days the answer is "insufficient data", not a slope through three points.
* **A materiality floor.** A 0.4% drift over a month is not a finding. Changes
  smaller than the day-to-day noise are reported as stable.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from hygeia.analysis.stats import mad, median, percent_change, theil_sen
from hygeia.core.metrics import CUMULATIVE_METRICS, format_value, label_for, spec_for
from hygeia.core.records import Observation, local_date


def daily_series(observations: Iterable[Observation]) -> dict[date, float]:
    """Collapse observations to one value per calendar day."""
    buckets: dict[date, list[float]] = {}
    metric = ""
    for obs in observations:
        metric = metric or obs.metric
        buckets.setdefault(local_date(obs.ts), []).append(obs.value)
    cumulative = metric in CUMULATIVE_METRICS
    return {
        day: (sum(values) if cumulative else sum(values) / len(values))
        for day, values in sorted(buckets.items())
        if values
    }


@dataclass
class Trend:
    """What one metric did over a window."""

    metric: str = ""
    n_days: int = 0
    window_days: int = 28
    recent_days: int = 7
    baseline: float = 0.0
    """Typical value over the earlier part of the window (median of days)."""
    recent: float = 0.0
    """Typical value over the most recent ``recent_days``."""
    change_pct: float = 0.0
    slope_per_day: float = 0.0
    direction: str = "insufficient"
    """'rising' | 'falling' | 'stable' | 'insufficient'."""
    better: bool | None = None
    """Whether the movement is in the metric's good direction, when known."""
    summary: str = ""
    evidence: list[str] = field(default_factory=list)

    def material(self) -> bool:
        return self.direction in {"rising", "falling"}


def trend(
    observations: Iterable[Observation],
    metric: str = "",
    window_days: int | None = None,
    recent_days: int = 7,
    now: datetime | None = None,
) -> Trend:
    """Compare the recent window against the earlier baseline for one metric."""
    from hygeia.config import settings

    window_days = window_days or settings.analysis.baseline_days
    observations = list(observations)
    metric = metric or (observations[0].metric if observations else "")
    result = Trend(metric=metric, window_days=window_days, recent_days=recent_days)

    series = daily_series(observations)
    result.n_days = len(series)
    if result.n_days < settings.analysis.min_points_for_trend:
        result.summary = (
            f"{label_for(metric)}: only {result.n_days} day(s) of data — "
            f"too few to call a trend (need {settings.analysis.min_points_for_trend})."
        )
        return result

    reference = local_date(now or datetime.now())
    cutoff = reference - timedelta(days=recent_days)
    recent_values = [v for day, v in series.items() if day > cutoff]
    baseline_values = [v for day, v in series.items() if day <= cutoff]

    # With no earlier period to compare against, fall back to splitting the
    # available days in half rather than reporting a change against nothing.
    if not baseline_values or not recent_values:
        days = sorted(series)
        midpoint = len(days) // 2
        baseline_values = [series[d] for d in days[:midpoint]]
        recent_values = [series[d] for d in days[midpoint:]]
    if not baseline_values or not recent_values:
        result.summary = f"{label_for(metric)}: not enough separation to compare periods."
        return result

    result.baseline = median(baseline_values)
    result.recent = median(recent_values)
    result.change_pct = percent_change(result.baseline, result.recent)

    days_sorted = sorted(series)
    origin = days_sorted[0]
    xs = [float((day - origin).days) for day in days_sorted]
    ys = [series[day] for day in days_sorted]
    result.slope_per_day = theil_sen(xs, ys)

    # Materiality: the change must exceed the metric's own day-to-day scatter.
    noise = mad(ys)
    moved = abs(result.recent - result.baseline)
    if (noise > 0 and moved < 0.5 * noise) or abs(result.change_pct) < 2.0:
        result.direction = "stable"
    else:
        result.direction = "rising" if result.recent > result.baseline else "falling"

    spec = spec_for(metric)
    if spec and result.direction in {"rising", "falling"}:
        if spec.direction == "higher_better":
            result.better = result.direction == "rising"
        elif spec.direction == "lower_better":
            result.better = result.direction == "falling"

    result.evidence = [
        f"{result.n_days} days of data over the last {window_days} days",
        f"baseline {format_value(metric, result.baseline)} → "
        f"recent {format_value(metric, result.recent)}",
        f"Theil–Sen slope {result.slope_per_day:+.3g} per day",
    ]
    result.summary = _summarise(result)
    return result


def _summarise(result: Trend) -> str:
    name = label_for(result.metric)
    if result.direction == "stable":
        return f"{name} is steady around {format_value(result.metric, result.recent)}."
    verb = "up" if result.direction == "rising" else "down"
    judgement = ""
    if result.better is True:
        judgement = " — moving the right way"
    elif result.better is False:
        judgement = " — moving the wrong way"
    return (
        f"{name} is {verb} {abs(result.change_pct):.0f}% "
        f"({format_value(result.metric, result.baseline)} → "
        f"{format_value(result.metric, result.recent)}){judgement}."
    )


def trends_for(
    vault: Any = None,
    metrics: Iterable[str] | None = None,
    window_days: int | None = None,
    recent_days: int = 7,
) -> list[Trend]:
    """Compute trends for several metrics, most material first."""
    from hygeia.config import settings

    if vault is None:
        from hygeia.vault.store import get_vault

        vault = get_vault()
    window_days = window_days or settings.analysis.baseline_days
    names = list(metrics) if metrics else list(vault.metrics())

    since = datetime.now() - timedelta(days=window_days)
    out: list[Trend] = []
    for name in names:
        observations = vault.observations(metric=name, since=since)
        if not observations:
            continue
        out.append(trend(observations, name, window_days, recent_days))

    out.sort(key=lambda t: (t.direction == "insufficient", -abs(t.change_pct)))
    return out
