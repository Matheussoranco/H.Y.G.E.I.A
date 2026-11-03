"""Unit and name normalisation — the choke point every importer passes through.

Two devices reporting "weight" in ``lb`` and ``kg``, or glucose in ``mg/dL``
and ``mmol/L``, must not produce two incomparable series. Everything is
converted to the canonical unit declared in :mod:`hygeia.core.metrics` at
import time, because converting at read time means every consumer has to
remember to — and one of them won't.
"""

from __future__ import annotations

import logging
import math
from typing import Any

from hygeia.core.metrics import canonical_metric, unit_for
from hygeia.core.records import Observation, try_parse_ts, utc_now

logger = logging.getLogger(__name__)


def _squash_unit(unit: str) -> str:
    """Normalise unit spelling: ``"Kg"``, ``"kg "``, ``"KG"`` → ``"kg"``."""
    return unit.strip().replace("µ", "u").replace("°", "").lower()


# Multiplicative conversions, keyed by (from, to) in squashed form.
_FACTORS: dict[tuple[str, str], float] = {
    # Mass
    ("lb", "kg"): 0.45359237,
    ("lbs", "kg"): 0.45359237,
    ("pound", "kg"): 0.45359237,
    ("st", "kg"): 6.35029318,
    ("g", "kg"): 0.001,
    ("oz", "g"): 28.349523125,
    ("kg", "g"): 1000.0,
    ("g", "mg"): 1000.0,
    ("mg", "g"): 0.001,
    ("ug", "mg"): 0.001,
    # Distance
    ("mi", "km"): 1.609344,
    ("mile", "km"): 1.609344,
    ("miles", "km"): 1.609344,
    ("m", "km"): 0.001,
    ("m", "cm"): 100.0,
    ("cm", "m"): 0.01,
    ("ft", "km"): 0.0003048,
    ("yd", "km"): 0.0009144,
    # Time
    ("s", "h"): 1.0 / 3600.0,
    ("sec", "h"): 1.0 / 3600.0,
    ("min", "h"): 1.0 / 60.0,
    ("h", "min"): 60.0,
    ("hr", "h"): 1.0,
    ("hours", "h"): 1.0,
    # Volume
    ("ml", "l"): 0.001,
    ("floz", "l"): 0.0295735,
    ("fl oz", "l"): 0.0295735,
    ("cup", "l"): 0.236588,
    # Energy
    ("cal", "kcal"): 0.001,
    ("j", "kcal"): 0.000239006,
    ("kj", "kcal"): 0.239006,
    # Per-minute counts: Apple writes both heart rate and respiratory rate in
    # count/min, so the pair is resolved by the metric's target unit, not by
    # assuming it is always a pulse.
    ("count/min", "bpm"): 1.0,
    ("count/min", "breaths/min"): 1.0,
    # Concentration — glucose only; the factor is analyte-specific because it
    # depends on molar mass, so this pair must never be applied generically.
    ("mmol/l", "mg/dl"): 18.0182,
    ("mg/dl", "mmol/l"): 1.0 / 18.0182,
}

# Units that are already canonical under a different spelling.
_SYNONYMS: dict[str, str] = {
    "count": "count",
    "steps": "count",
    "bpm": "bpm",
    "beats/min": "bpm",
    "ms": "ms",
    "msec": "ms",
    "percent": "%",
    "pct": "%",
    "%": "%",
    "kcal": "kcal",
    "cal": "cal",
    "c": "°C",
    "degc": "°C",
    "celsius": "°C",
    "f": "°F",
    "degf": "°F",
    "fahrenheit": "°F",
    "mmhg": "mmHg",
    "kg": "kg",
    "km": "km",
    "l": "L",
    "h": "h",
    "mg": "mg",
    "g": "g",
    "mg/dl": "mg/dL",
    "mmol/l": "mmol/L",
    "ml/kg/min": "mL/kg/min",
    "breaths/min": "breaths/min",
    "count/min": "count/min",
    "score": "score",
}


def convert(value: float, from_unit: str, to_unit: str) -> float | None:
    """Convert ``value`` between units, or ``None`` if the pair is unknown."""
    src, dst = _squash_unit(from_unit), _squash_unit(to_unit)
    if not src or not dst or src == dst:
        return value
    # Temperature is affine, not multiplicative.
    if src in {"f", "degf", "fahrenheit"} and dst in {"c", "degc", "celsius"}:
        return (value - 32.0) * 5.0 / 9.0
    if src in {"c", "degc", "celsius"} and dst in {"f", "degf", "fahrenheit"}:
        return value * 9.0 / 5.0 + 32.0
    factor = _FACTORS.get((src, dst))
    if factor is not None:
        return value * factor
    inverse = _FACTORS.get((dst, src))
    if inverse:
        return value / inverse
    return None


def canonical_unit(unit: str) -> str:
    """Map a unit spelling to its canonical form, or return it unchanged."""
    return _SYNONYMS.get(_squash_unit(unit), unit.strip())


def normalize(
    metric: str,
    value: Any,
    unit: str = "",
    ts: Any = None,
    source: str = "manual",
    device: str = "",
    meta: dict[str, Any] | None = None,
) -> Observation | None:
    """Build a canonical :class:`Observation`, or ``None`` if unmappable.

    Returning ``None`` rather than raising is deliberate: importers process
    hundreds of thousands of rows and a single unrecognised type must not abort
    the run. The caller records the miss via ``ImportResult.note_unknown``.
    """
    canonical = canonical_metric(metric)
    if canonical is None:
        return None

    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(numeric):
        return None

    target_unit = unit_for(canonical)
    given = canonical_unit(unit) if unit else target_unit

    if target_unit and given and given != target_unit:
        converted = convert(numeric, given, target_unit)
        if converted is None:
            logger.debug("unconvertible unit for %s: %s → %s", canonical, given, target_unit)
            # Never put a value into a series whose unit it does not have. A
            # value of 5 kg is not a valid glucose reading merely because the
            # metric's canonical unit is mg/dL.
            return None
        numeric = converted

    parsed_ts = try_parse_ts(ts) if ts is not None else utc_now()
    if parsed_ts is None:
        logger.debug("invalid timestamp for %s: %r", canonical, ts)
        return None

    return Observation(
        metric=canonical,
        value=numeric,
        unit=target_unit or given,
        ts=parsed_ts,
        source=source,
        device=device,
        meta=meta or {},
    )
