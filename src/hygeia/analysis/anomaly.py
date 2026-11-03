"""Anomaly detection — which readings are genuinely unusual *for this person*.

Population reference ranges answer "is this normal for a human"; that question
misses the runner whose resting heart rate climbed from 44 to 58 bpm and is
still comfortably "normal". This module answers the other question: is this
unusual against your own recent history?

Both matter, so :func:`scan` reports each separately and never conflates them.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from hygeia.analysis.reference import evaluate
from hygeia.analysis.stats import mad, median, robust_z, stdev
from hygeia.analysis.trends import daily_series
from hygeia.core.metrics import format_value, label_for
from hygeia.core.records import Observation, local_date


@dataclass
class Anomaly:
    """One day that stood out from the personal baseline."""

    metric: str = ""
    on: date | None = None
    value: float = 0.0
    baseline: float = 0.0
    z: float = 0.0
    direction: str = "high"
    """'high' or 'low' relative to the personal baseline."""
    severity: str = "watch"
    """'watch' | 'act' — |z| beyond ~4.5 is escalated."""
    summary: str = ""
    evidence: list[str] = field(default_factory=list)


def detect(
    observations: Iterable[Observation],
    metric: str = "",
    z_threshold: float | None = None,
    min_days: int = 10,
) -> list[Anomaly]:
    """Flag days whose value deviates from the personal baseline.

    Requires ``min_days`` of history: a MAD computed from four days will call
    the fifth an outlier roughly at random.
    """
    from hygeia.config import settings

    z_threshold = z_threshold or settings.analysis.anomaly_z
    observations = list(observations)
    metric = metric or (observations[0].metric if observations else "")
    series = daily_series(observations)
    if len(series) < min_days:
        return []

    values = list(series.values())
    centre = median(values)
    spread = mad(values)
    # Bail only when there is genuinely nothing to judge against. A zero MAD
    # alone is not that case: a near-flat baseline with one large excursion has
    # MAD 0 but is precisely when a flag is wanted, and robust_z already falls
    # back to a classical z-score there.
    if spread == 0 and stdev(values) == 0:
        return []

    out: list[Anomaly] = []
    for day, value in series.items():
        z = robust_z(value, values)
        if abs(z) < z_threshold:
            continue
        out.append(
            Anomaly(
                metric=metric,
                on=day,
                value=value,
                baseline=centre,
                z=z,
                direction="high" if value > centre else "low",
                severity="act" if abs(z) >= 4.5 else "watch",
                summary=(
                    f"{label_for(metric)} on {day.isoformat()} was "
                    f"{format_value(metric, value)}, well {'above' if value > centre else 'below'} "
                    f"your usual {format_value(metric, centre)}."
                ),
                evidence=[
                    f"robust z-score {z:+.1f} against {len(values)} days",
                    f"personal median {format_value(metric, centre)}, "
                    f"MAD {spread:.3g}, SD {stdev(values):.3g}",
                ],
            )
        )
    out.sort(key=lambda a: -abs(a.z))
    return out


@dataclass
class OutOfRange:
    """A latest value sitting outside the published reference range."""

    metric: str = ""
    value: float = 0.0
    status: str = "unknown"
    message: str = ""
    on: date | None = None


def check_reference(
    vault: Any = None,
    metrics: Iterable[str] | None = None,
) -> list[OutOfRange]:
    """Judge each metric's most recent value against its reference range."""
    if vault is None:
        from hygeia.vault.store import get_vault

        vault = get_vault()

    names = list(metrics) if metrics else list(vault.metrics())
    out: list[OutOfRange] = []
    for name in names:
        latest = vault.latest(name)
        if latest is None:
            continue
        assessment = evaluate(name, latest.value, unit=latest.unit)
        if assessment.status in {"low", "high", "borderline"}:
            out.append(
                OutOfRange(
                    metric=name,
                    value=latest.value,
                    status=assessment.status,
                    message=f"{label_for(name)} is {format_value(name, latest.value)} — "
                    f"{assessment.message}",
                    on=local_date(latest.ts),
                )
            )
    return out


def scan(
    vault: Any = None,
    metrics: Iterable[str] | None = None,
    days: int | None = None,
) -> dict[str, Any]:
    """Run both checks over the vault and return them separately."""
    from hygeia.config import settings

    if vault is None:
        from hygeia.vault.store import get_vault

        vault = get_vault()
    days = days or settings.analysis.baseline_days
    since = datetime.now() - timedelta(days=days)
    names = list(metrics) if metrics else list(vault.metrics())

    personal: list[Anomaly] = []
    for name in names:
        observations = vault.observations(metric=name, since=since)
        if observations:
            personal += detect(observations, name)

    return {
        "personal": sorted(personal, key=lambda a: -abs(a.z)),
        "reference": check_reference(vault, names),
        "window_days": days,
    }
