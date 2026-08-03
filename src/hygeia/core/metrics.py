"""The canonical metric catalogue — one name and one unit per measurement.

Every importer in :mod:`hygeia.ingest` funnels into these names, so an Apple
Watch ``HKQuantityTypeIdentifierRestingHeartRate``, a Fitbit ``restingHeartRate``
and a CSV column called ``RHR`` all land as the single metric
``resting_heart_rate`` in bpm.  Analysis code can then assume one name, one
unit, one direction of "better" — without that, comparing two devices silently
compares two different things.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Direction = Literal["higher_better", "lower_better", "range_better", "neutral"]


@dataclass(frozen=True)
class MetricSpec:
    """Definition of one canonical metric."""

    name: str
    unit: str
    label: str
    direction: Direction = "neutral"
    aliases: tuple[str, ...] = field(default_factory=tuple)
    """Vendor-specific spellings that normalise to :attr:`name`."""
    precision: int = 1
    """Decimal places to use when displaying the value."""
    category: str = "general"


METRICS: dict[str, MetricSpec] = {
    spec.name: spec
    for spec in (
        # ── Cardiovascular ──────────────────────────────────────────────────
        MetricSpec(
            "heart_rate",
            "bpm",
            "Heart rate",
            "range_better",
            ("hr", "heartrate", "pulse", "hkquantitytypeidentifierheartrate"),
            0,
            "cardio",
        ),
        MetricSpec(
            "resting_heart_rate",
            "bpm",
            "Resting heart rate",
            "lower_better",
            (
                "rhr",
                "restinghr",
                "restingheartrate",
                "hkquantitytypeidentifierrestingheartrate",
            ),
            0,
            "cardio",
        ),
        MetricSpec(
            "hrv",
            "ms",
            "Heart-rate variability (SDNN)",
            "higher_better",
            (
                "hrv_sdnn",
                "sdnn",
                "heartratevariability",
                "hkquantitytypeidentifierheartratevariabilitysdnn",
            ),
            0,
            "cardio",
        ),
        MetricSpec(
            "systolic_bp",
            "mmHg",
            "Systolic blood pressure",
            "range_better",
            ("systolic", "sbp", "bp_systolic", "hkquantitytypeidentifierbloodpressuresystolic"),
            0,
            "cardio",
        ),
        MetricSpec(
            "diastolic_bp",
            "mmHg",
            "Diastolic blood pressure",
            "range_better",
            ("diastolic", "dbp", "bp_diastolic", "hkquantitytypeidentifierbloodpressurediastolic"),
            0,
            "cardio",
        ),
        MetricSpec(
            "vo2max",
            "mL/kg/min",
            "VO₂ max",
            "higher_better",
            ("vo2_max", "cardiofitness", "hkquantitytypeidentifiervo2max"),
            1,
            "cardio",
        ),
        # ── Respiratory ─────────────────────────────────────────────────────
        MetricSpec(
            "spo2",
            "%",
            "Blood oxygen",
            "higher_better",
            ("oxygen_saturation", "o2sat", "hkquantitytypeidentifieroxygensaturation"),
            0,
            "respiratory",
        ),
        MetricSpec(
            "respiratory_rate",
            "breaths/min",
            "Respiratory rate",
            "range_better",
            ("breathing_rate", "hkquantitytypeidentifierrespiratoryrate"),
            1,
            "respiratory",
        ),
        # ── Activity ────────────────────────────────────────────────────────
        MetricSpec(
            "steps",
            "count",
            "Steps",
            "higher_better",
            ("step_count", "hkquantitytypeidentifierstepcount"),
            0,
            "activity",
        ),
        MetricSpec(
            "active_energy",
            "kcal",
            "Active energy",
            "higher_better",
            (
                "active_calories",
                "activeenergyburned",
                "hkquantitytypeidentifieractiveenergyburned",
            ),
            0,
            "activity",
        ),
        MetricSpec(
            "exercise_minutes",
            "min",
            "Exercise minutes",
            "higher_better",
            ("active_minutes", "hkquantitytypeidentifierapplexercisetime"),
            0,
            "activity",
        ),
        MetricSpec(
            "distance",
            "km",
            "Distance",
            "higher_better",
            (
                "distance_km",
                "distancewalkingrunning",
                "hkquantitytypeidentifierdistancewalkingrunning",
            ),
            2,
            "activity",
        ),
        # ── Sleep ───────────────────────────────────────────────────────────
        MetricSpec(
            "sleep_duration",
            "h",
            "Sleep duration",
            "range_better",
            ("sleep_hours", "asleep", "totalsleep", "hkcategorytypeidentifiersleepanalysis"),
            2,
            "sleep",
        ),
        MetricSpec("sleep_efficiency", "%", "Sleep efficiency", "higher_better", (), 0, "sleep"),
        MetricSpec("deep_sleep", "h", "Deep sleep", "higher_better", ("sws",), 2, "sleep"),
        MetricSpec("rem_sleep", "h", "REM sleep", "higher_better", ("rem",), 2, "sleep"),
        # ── Body ────────────────────────────────────────────────────────────
        MetricSpec(
            "weight",
            "kg",
            "Weight",
            "range_better",
            ("body_mass", "bodyweight", "hkquantitytypeidentifierbodymass"),
            2,
            "body",
        ),
        MetricSpec(
            "body_fat",
            "%",
            "Body fat",
            "range_better",
            ("bodyfat", "fat_percentage", "hkquantitytypeidentifierbodyfatpercentage"),
            1,
            "body",
        ),
        MetricSpec(
            "lean_mass", "kg", "Lean body mass", "higher_better", ("muscle_mass",), 2, "body"
        ),
        MetricSpec("bmi", "kg/m²", "BMI", "range_better", ("body_mass_index",), 1, "body"),
        MetricSpec("waist", "cm", "Waist circumference", "lower_better", ("waist_cm",), 1, "body"),
        MetricSpec(
            "body_temperature",
            "°C",
            "Body temperature",
            "range_better",
            ("temperature", "temp", "hkquantitytypeidentifierbodytemperature"),
            1,
            "body",
        ),
        # ── Metabolic ───────────────────────────────────────────────────────
        MetricSpec(
            "glucose",
            "mg/dL",
            "Blood glucose",
            "range_better",
            (
                "blood_glucose",
                "bg",
                "cgm",
                "glucose_value",
                "hkquantitytypeidentifierbloodglucose",
            ),
            0,
            "metabolic",
        ),
        MetricSpec(
            "dietary_energy",
            "kcal",
            "Calories eaten",
            "range_better",
            ("calories", "energy_intake", "hkquantitytypeidentifierdietaryenergyconsumed"),
            0,
            "metabolic",
        ),
        MetricSpec(
            "protein",
            "g",
            "Protein",
            "higher_better",
            ("dietary_protein", "hkquantitytypeidentifierdietaryprotein"),
            1,
            "metabolic",
        ),
        MetricSpec(
            "carbs", "g", "Carbohydrate", "neutral", ("dietary_carbohydrates",), 1, "metabolic"
        ),
        MetricSpec("fat", "g", "Fat", "neutral", ("dietary_fattotal",), 1, "metabolic"),
        MetricSpec("fiber", "g", "Fibre", "higher_better", ("dietary_fiber",), 1, "metabolic"),
        MetricSpec("sodium", "mg", "Sodium", "lower_better", ("dietary_sodium",), 0, "metabolic"),
        MetricSpec(
            "water",
            "L",
            "Water intake",
            "higher_better",
            ("hydration", "dietary_water", "hkquantitytypeidentifierdietarywater"),
            2,
            "metabolic",
        ),
        # ── Subjective ──────────────────────────────────────────────────────
        MetricSpec("mood", "score", "Mood (1–10)", "higher_better", (), 1, "wellbeing"),
        MetricSpec("stress", "score", "Stress (1–10)", "lower_better", (), 1, "wellbeing"),
        MetricSpec("energy", "score", "Energy (1–10)", "higher_better", (), 1, "wellbeing"),
        MetricSpec("pain", "score", "Pain (0–10)", "lower_better", (), 1, "wellbeing"),
    )
}


def _squash(name: str) -> str:
    """Reduce a name to comparable form: lowercase, alphanumerics only."""
    return "".join(ch for ch in name.lower() if ch.isalnum())


# Reverse index, squashed at import time so lookup is a single dict hit rather
# than a scan over every alias.
_ALIAS_INDEX: dict[str, str] = {}
for _spec in METRICS.values():
    _ALIAS_INDEX[_squash(_spec.name)] = _spec.name
    for _alias in _spec.aliases:
        _ALIAS_INDEX[_squash(_alias)] = _spec.name


def canonical_metric(name: str) -> str | None:
    """Map a vendor spelling to its canonical metric name, or ``None``.

    Matching is case- and separator-insensitive: ``"Resting Heart Rate"``,
    ``"resting-heart-rate"`` and ``"RestingHeartRate"`` all resolve.
    """
    if not name:
        return None
    return _ALIAS_INDEX.get(_squash(name))


def spec_for(metric: str) -> MetricSpec | None:
    """Return the :class:`MetricSpec` for a canonical name."""
    return METRICS.get(metric)


def unit_for(metric: str) -> str:
    """Canonical unit for a metric, or an empty string if unknown."""
    spec = METRICS.get(metric)
    return spec.unit if spec else ""


def label_for(metric: str) -> str:
    """Human-readable label, falling back to the raw name."""
    spec = METRICS.get(metric)
    return spec.label if spec else metric.replace("_", " ").capitalize()


def format_value(metric: str, value: float) -> str:
    """Render a value with its metric's precision and unit."""
    spec = METRICS.get(metric)
    if spec is None:
        return f"{value:g}"
    return f"{value:.{spec.precision}f} {spec.unit}".strip()


def metrics_in(category: str) -> list[str]:
    """All canonical metric names in a category, sorted."""
    return sorted(name for name, spec in METRICS.items() if spec.category == category)


# Metrics that accumulate over a period rather than describing a state at an
# instant. Summing a day of heart-rate samples is meaningless; summing a day of
# step deltas is the point. Every aggregation in the codebase consults this.
CUMULATIVE_METRICS = frozenset(
    {
        "steps",
        "active_energy",
        "exercise_minutes",
        "distance",
        "dietary_energy",
        "protein",
        "carbs",
        "fat",
        "fiber",
        "sodium",
        "water",
    }
)


def aggregate_for(metric: str) -> str:
    """``'sum'`` for cumulative metrics, ``'mean'`` for state metrics."""
    return "sum" if metric in CUMULATIVE_METRICS else "mean"
