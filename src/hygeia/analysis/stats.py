"""Statistical primitives — pure Python, no numpy required.

Everything here works on plain lists so the core install stays dependency-free.
The estimators are deliberately *robust* ones (median, MAD, Theil–Sen) rather
than the textbook mean/σ/least-squares set, because personal health data is
full of legitimate outliers: a single 190 bpm reading during a sprint should
not move the resting baseline, and one forgotten watch charge should not
create a downward step trend.
"""

from __future__ import annotations

import math
from collections.abc import Sequence


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def median(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def quantile(values: Sequence[float], q: float) -> float:
    """Linear-interpolated quantile, ``q`` in 0..1."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = max(0.0, min(1.0, q)) * (len(ordered) - 1)
    low = math.floor(position)
    high = math.ceil(position)
    if low == high:
        return ordered[low]
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def stdev(values: Sequence[float]) -> float:
    """Sample standard deviation (0.0 for fewer than two points)."""
    if len(values) < 2:
        return 0.0
    average = mean(values)
    variance = sum((v - average) ** 2 for v in values) / (len(values) - 1)
    return math.sqrt(variance)


def mad(values: Sequence[float]) -> float:
    """Median absolute deviation — the robust analogue of σ."""
    if not values:
        return 0.0
    centre = median(values)
    return median([abs(v - centre) for v in values])


def robust_z(value: float, values: Sequence[float]) -> float:
    """MAD-based z-score.

    The 0.6745 factor makes MAD comparable to a standard deviation for normal
    data, so the usual "|z| > 3 is unusual" intuition still applies. Falls back
    to the classical z when MAD is zero (a run of identical readings), and
    returns 0.0 when there is no spread at all to judge against.
    """
    if not values:
        return 0.0
    deviation = mad(values)
    if deviation > 0:
        return 0.6745 * (value - median(values)) / deviation
    spread = stdev(values)
    if spread > 0:
        return (value - mean(values)) / spread
    return 0.0


def theil_sen(xs: Sequence[float], ys: Sequence[float]) -> float:
    """Median of pairwise slopes — a regression that outliers cannot drag.

    Exact for small samples. Above ~200 points the pair count is capped by
    striding, since a full O(n²) scan over a year of five-minute CGM data is
    ~1.6 billion pairs and the median slope is stable long before that.
    """
    n = min(len(xs), len(ys))
    if n < 2:
        return 0.0
    step = max(1, n // 200)
    slopes: list[float] = []
    for i in range(0, n, step):
        for j in range(i + step, n, step):
            dx = xs[j] - xs[i]
            if dx != 0:
                slopes.append((ys[j] - ys[i]) / dx)
    return median(slopes) if slopes else 0.0


def pearson(xs: Sequence[float], ys: Sequence[float]) -> float:
    """Pearson correlation coefficient; 0.0 when undefined."""
    n = min(len(xs), len(ys))
    if n < 3:
        return 0.0
    mx, my = mean(xs[:n]), mean(ys[:n])
    num = sum((xs[i] - mx) * (ys[i] - my) for i in range(n))
    dx = math.sqrt(sum((xs[i] - mx) ** 2 for i in range(n)))
    dy = math.sqrt(sum((ys[i] - my) ** 2 for i in range(n)))
    if dx == 0 or dy == 0:
        return 0.0
    return num / (dx * dy)


def _ranks(values: Sequence[float]) -> list[float]:
    """Ranks with ties averaged."""
    indexed = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    position = 0
    while position < len(indexed):
        end = position
        while end + 1 < len(indexed) and values[indexed[end + 1]] == values[indexed[position]]:
            end += 1
        average = (position + end) / 2.0 + 1.0
        for k in range(position, end + 1):
            ranks[indexed[k]] = average
        position = end + 1
    return ranks


def spearman(xs: Sequence[float], ys: Sequence[float]) -> float:
    """Rank correlation — catches monotone but non-linear relationships."""
    n = min(len(xs), len(ys))
    if n < 3:
        return 0.0
    return pearson(_ranks(xs[:n]), _ranks(ys[:n]))


def correlation_strength(r: float) -> str:
    """Plain-language label for a correlation coefficient."""
    magnitude = abs(r)
    if magnitude >= 0.7:
        return "strong"
    if magnitude >= 0.5:
        return "moderate"
    if magnitude >= 0.3:
        return "weak"
    return "negligible"


def rolling(values: Sequence[float], window: int) -> list[float]:
    """Trailing rolling mean; the first ``window-1`` entries use what exists."""
    if window < 1:
        return list(values)
    out: list[float] = []
    for index in range(len(values)):
        start = max(0, index - window + 1)
        out.append(mean(values[start : index + 1]))
    return out


def percent_change(old: float, new: float) -> float:
    """Percentage change from ``old`` to ``new``; 0.0 when ``old`` is zero."""
    if old == 0:
        return 0.0
    return (new - old) / abs(old) * 100.0
