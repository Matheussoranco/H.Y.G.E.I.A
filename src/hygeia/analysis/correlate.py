"""Correlation between metrics — "does my sleep actually affect my resting HR?"

This is the module most likely to mislead, so it is the most hedged. Every
result carries the number of overlapping days behind it, and
:meth:`Correlation.caveat` states plainly that an observational association in
one person's data is a hypothesis to test, not a mechanism.

Lags are supported because physiology is delayed: a hard workout raises resting
heart rate the *following* night, and a late meal shows up in the next
morning's glucose. Scanning lags also inflates the false-positive rate, so the
scanner reports how many combinations it tried.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from hygeia.analysis.stats import correlation_strength, pearson, spearman
from hygeia.analysis.trends import daily_series
from hygeia.core.metrics import label_for
from hygeia.core.records import Observation

MIN_OVERLAP = 10
"""Fewer overlapping days than this and no coefficient is reported at all."""


@dataclass
class Correlation:
    """An association between two daily series, at one lag."""

    metric_a: str = ""
    metric_b: str = ""
    r: float = 0.0
    """Pearson coefficient."""
    rho: float = 0.0
    """Spearman rank coefficient — robust to non-linearity."""
    n: int = 0
    lag_days: int = 0
    """``metric_b`` is compared against ``metric_a`` shifted this many days."""
    strength: str = "negligible"
    summary: str = ""
    evidence: list[str] = field(default_factory=list)

    def meaningful(self) -> bool:
        return self.n >= MIN_OVERLAP and abs(self.r) >= 0.3

    def caveat(self) -> str:
        return (
            "This is an association in your own day-to-day data, not proof of cause. "
            "Confounders (a busy week, an illness, a holiday) move many metrics at once."
        )


def _aligned(
    series_a: dict[Any, float],
    series_b: dict[Any, float],
    lag_days: int,
) -> tuple[list[float], list[float]]:
    """Pair up two daily series, shifting ``b`` forward by ``lag_days``."""
    xs: list[float] = []
    ys: list[float] = []
    for day, value in series_a.items():
        target = day + timedelta(days=lag_days)
        if target in series_b:
            xs.append(value)
            ys.append(series_b[target])
    return xs, ys


def correlate(
    observations_a: Iterable[Observation],
    observations_b: Iterable[Observation],
    lag_days: int = 0,
) -> Correlation:
    """Correlate two metrics' daily series at a fixed lag."""
    list_a = list(observations_a)
    list_b = list(observations_b)
    metric_a = list_a[0].metric if list_a else ""
    metric_b = list_b[0].metric if list_b else ""

    result = Correlation(metric_a=metric_a, metric_b=metric_b, lag_days=lag_days)
    xs, ys = _aligned(daily_series(list_a), daily_series(list_b), lag_days)
    result.n = len(xs)
    if result.n < MIN_OVERLAP:
        result.summary = (
            f"Only {result.n} overlapping day(s) between {label_for(metric_a)} and "
            f"{label_for(metric_b)} — not enough to say anything."
        )
        return result

    result.r = pearson(xs, ys)
    result.rho = spearman(xs, ys)
    result.strength = correlation_strength(result.r)
    sign = "higher" if result.r > 0 else "lower"
    when = "the same day" if lag_days == 0 else f"{lag_days} day(s) later"
    result.summary = (
        f"{result.strength.capitalize()} association: days with higher "
        f"{label_for(metric_a)} tend to show {sign} {label_for(metric_b)} {when} "
        f"(r={result.r:+.2f}, n={result.n})."
    )
    result.evidence = [
        f"{result.n} overlapping days",
        f"Pearson r={result.r:+.2f}, Spearman ρ={result.rho:+.2f}",
    ]
    return result


def scan(
    target: str,
    vault: Any = None,
    candidates: Iterable[str] | None = None,
    days: int = 90,
    max_lag: int = 1,
) -> dict[str, Any]:
    """Search for metrics associated with ``target``, over lags 0..``max_lag``.

    Returns the ranked hits plus the number of comparisons made, because a
    reader deserves to know that "the strongest of 40 correlations" is a much
    weaker claim than "the one correlation I tested".
    """
    if vault is None:
        from hygeia.vault.store import get_vault

        vault = get_vault()

    since = datetime.now() - timedelta(days=days)
    target_obs = vault.observations(metric=target, since=since)
    if not target_obs:
        return {"target": target, "results": [], "comparisons": 0, "note": "no data for target"}

    names = [n for n in (candidates or vault.metrics()) if n != target]
    results: list[Correlation] = []
    comparisons = 0
    for name in names:
        other = vault.observations(metric=name, since=since)
        if not other:
            continue
        for lag in range(0, max_lag + 1):
            comparisons += 1
            found = correlate(target_obs, other, lag_days=lag)
            if found.meaningful():
                results.append(found)

    results.sort(key=lambda c: -abs(c.r))
    return {
        "target": target,
        "results": results,
        "comparisons": comparisons,
        "window_days": days,
        "note": (
            f"{comparisons} comparisons were made; with that many tests some strong-looking "
            f"associations will appear by chance alone."
        ),
    }
