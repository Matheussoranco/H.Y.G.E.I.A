"""Population reference ranges for vitals and common lab analytes.

Two things this module is careful about:

1. **A reference range is not a treatment threshold.** Being outside one means
   "unusual for the reference population", not "ill". The assessment text says
   so, because a bare "HIGH" next to a number is how people frighten
   themselves at 2am over a value their clinician would shrug at.
2. **Ranges vary.** They differ by age, sex, assay and laboratory. Where a lab
   supplied its own interval with a result, that interval wins — these are only
   the fallback for data that arrived without one.

Sources are the conventional adult intervals published by major clinical
laboratories and the relevant professional bodies (e.g. ACC/AHA for blood
pressure, ADA for glucose and HbA1c). Values are given in the canonical units
declared in :mod:`hygeia.core.metrics`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Status = Literal["low", "normal", "borderline", "high", "unknown"]


@dataclass(frozen=True)
class ReferenceRange:
    """A normal interval, with optional 'borderline' shoulders."""

    low: float | None
    high: float | None
    unit: str = ""
    note: str = ""
    borderline_low: float | None = None
    """Below ``low`` but above this is 'borderline low' rather than 'low'."""
    borderline_high: float | None = None
    """Above ``high`` but below this is 'borderline high' rather than 'high'."""
    sex: Literal["male", "female", "any"] = "any"


@dataclass
class Assessment:
    """One value judged against a range."""

    metric: str
    value: float
    status: Status = "unknown"
    range: ReferenceRange | None = None
    message: str = ""

    def abnormal(self) -> bool:
        return self.status in {"low", "high"}


# ── Vitals ─────────────────────────────────────────────────────────────────

VITAL_RANGES: dict[str, tuple[ReferenceRange, ...]] = {
    "resting_heart_rate": (
        ReferenceRange(50, 80, "bpm", "trained athletes are often lower and still healthy"),
    ),
    "heart_rate": (ReferenceRange(60, 100, "bpm", "at rest; exercise values are expected higher"),),
    "hrv": (
        ReferenceRange(
            20, 200, "ms", "highly individual — your own baseline matters more than the range"
        ),
    ),
    "systolic_bp": (ReferenceRange(90, 120, "mmHg", "ACC/AHA normal", borderline_high=130),),
    "diastolic_bp": (ReferenceRange(60, 80, "mmHg", "ACC/AHA normal", borderline_high=85),),
    "spo2": (ReferenceRange(95, 100, "%", "at sea level", borderline_low=93),),
    "respiratory_rate": (ReferenceRange(12, 20, "breaths/min", "adult, at rest"),),
    "body_temperature": (ReferenceRange(36.1, 37.5, "°C", "oral; varies with time of day"),),
    "bmi": (
        ReferenceRange(
            18.5,
            25.0,
            "kg/m²",
            "a population screen, not a body-composition measure — it misreads "
            "muscular and older bodies",
            borderline_high=30.0,
        ),
    ),
    "body_fat": (
        ReferenceRange(8, 20, "%", "adult male", sex="male"),
        ReferenceRange(21, 33, "%", "adult female", sex="female"),
    ),
    "waist": (
        ReferenceRange(None, 94, "cm", "raised cardiometabolic risk above", sex="male"),
        ReferenceRange(None, 80, "cm", "raised cardiometabolic risk above", sex="female"),
    ),
    "glucose": (ReferenceRange(70, 99, "mg/dL", "fasting; ADA", borderline_high=125),),
    "vo2max": (
        ReferenceRange(35, 60, "mL/kg/min", "adult male, age-dependent", sex="male"),
        ReferenceRange(27, 50, "mL/kg/min", "adult female, age-dependent", sex="female"),
    ),
    "sleep_duration": (
        ReferenceRange(7, 9, "h", "adult recommendation (AASM/SRS)", borderline_low=6),
    ),
    "sleep_efficiency": (ReferenceRange(85, 100, "%", "time asleep ÷ time in bed"),),
}

# ── Lab analytes (matched case-insensitively by name) ──────────────────────

LAB_RANGES: dict[str, tuple[ReferenceRange, ...]] = {
    "hba1c": (ReferenceRange(4.0, 5.6, "%", "ADA: 5.7–6.4 is prediabetes", borderline_high=6.4),),
    "haemoglobin": (
        ReferenceRange(13.5, 17.5, "g/dL", "adult male", sex="male"),
        ReferenceRange(12.0, 15.5, "g/dL", "adult female", sex="female"),
    ),
    "hemoglobin": (
        ReferenceRange(13.5, 17.5, "g/dL", "adult male", sex="male"),
        ReferenceRange(12.0, 15.5, "g/dL", "adult female", sex="female"),
    ),
    "ferritin": (
        ReferenceRange(30, 400, "ng/mL", "adult male", sex="male"),
        ReferenceRange(15, 200, "ng/mL", "adult female", sex="female"),
    ),
    "total cholesterol": (ReferenceRange(None, 200, "mg/dL", "desirable", borderline_high=239),),
    "ldl cholesterol": (ReferenceRange(None, 100, "mg/dL", "optimal", borderline_high=159),),
    "hdl cholesterol": (ReferenceRange(40, None, "mg/dL", "higher is protective"),),
    "triglycerides": (ReferenceRange(None, 150, "mg/dL", "normal", borderline_high=199),),
    "creatinine": (
        ReferenceRange(0.74, 1.35, "mg/dL", "adult male", sex="male"),
        ReferenceRange(0.59, 1.04, "mg/dL", "adult female", sex="female"),
    ),
    "egfr": (ReferenceRange(90, None, "mL/min/1.73m²", "≥60 generally adequate"),),
    "alt": (ReferenceRange(7, 55, "U/L", ""),),
    "ast": (ReferenceRange(8, 48, "U/L", ""),),
    "tsh": (ReferenceRange(0.4, 4.0, "mIU/L", ""),),
    "free t4": (ReferenceRange(0.8, 1.8, "ng/dL", ""),),
    "vitamin d (25-oh)": (
        ReferenceRange(30, 100, "ng/mL", "sufficiency; 20–29 is insufficient", borderline_low=20),
    ),
    "vitamin b12": (ReferenceRange(200, 900, "pg/mL", "", borderline_low=200),),
    "iron": (ReferenceRange(60, 170, "µg/dL", ""),),
    "sodium": (ReferenceRange(135, 145, "mmol/L", ""),),
    "potassium": (ReferenceRange(3.5, 5.2, "mmol/L", ""),),
    "calcium": (ReferenceRange(8.6, 10.3, "mg/dL", ""),),
    "albumin": (ReferenceRange(3.5, 5.0, "g/dL", ""),),
    "c-reactive protein": (ReferenceRange(None, 3.0, "mg/L", "hs-CRP cardiovascular risk"),),
    "wbc": (ReferenceRange(4.5, 11.0, "10³/µL", ""),),
    "rbc": (
        ReferenceRange(4.7, 6.1, "10⁶/µL", "adult male", sex="male"),
        ReferenceRange(4.2, 5.4, "10⁶/µL", "adult female", sex="female"),
    ),
    "platelets": (ReferenceRange(150, 450, "10³/µL", ""),),
}


def _pick(candidates: tuple[ReferenceRange, ...], sex: str) -> ReferenceRange | None:
    """Choose the range matching the profile's sex, else the generic one."""
    if not candidates:
        return None
    for candidate in candidates:
        if candidate.sex == sex:
            return candidate
    for candidate in candidates:
        if candidate.sex == "any":
            return candidate
    # Sex-specific ranges exist but the profile does not say which. Returning
    # None is more honest than picking one and mislabelling the result.
    return None


def range_for(name: str, sex: str | None = None) -> ReferenceRange | None:
    """Look up a reference range for a metric or lab analyte."""
    if sex is None:
        from hygeia.config import settings

        sex = settings.profile.sex
    key = name.strip().casefold()
    candidates = VITAL_RANGES.get(key) or LAB_RANGES.get(key)
    if candidates is None:
        return None
    return _pick(candidates, sex or "unspecified")


def _convert_to_reference(value: float, unit: str, target: str) -> float | None:
    """Express ``value`` in the reference range's unit, or None if incompatible.

    Names collide across domains — "sodium" is both a dietary metric in mg and
    a serum analyte in mmol/L — so a range only applies when the measurement can
    be converted into its unit.
    """
    if not unit or not target:
        return value
    from hygeia.ingest.normalize import canonical_unit, convert

    source, destination = canonical_unit(unit), canonical_unit(target)
    if source == destination:
        return value
    return convert(value, source, destination)


def evaluate(
    name: str,
    value: float,
    sex: str | None = None,
    unit: str = "",
) -> Assessment:
    """Judge one value against its reference range."""
    reference = range_for(name, sex)
    if reference is None:
        return Assessment(
            metric=name,
            value=value,
            status="unknown",
            message="no reference range on file for this measurement",
        )
    converted = _convert_to_reference(value, unit, reference.unit)
    if converted is None:
        return Assessment(
            metric=name,
            value=value,
            status="unknown",
            message="no reference range on file for this measurement",
        )
    value = converted

    status: Status = "normal"
    if reference.low is not None and value < reference.low:
        status = (
            "borderline"
            if reference.borderline_low is not None and value >= reference.borderline_low
            else "low"
        )
    elif reference.high is not None and value > reference.high:
        status = (
            "borderline"
            if reference.borderline_high is not None and value <= reference.borderline_high
            else "high"
        )

    bounds = _describe_bounds(reference)
    if status == "normal":
        message = f"within the usual range ({bounds})"
    elif status == "borderline":
        message = f"just outside the usual range ({bounds}) — worth watching, not alarming"
    else:
        message = f"outside the usual range ({bounds})"
    if reference.note:
        message += f" — {reference.note}"

    return Assessment(metric=name, value=value, status=status, range=reference, message=message)


def _describe_bounds(reference: ReferenceRange) -> str:
    unit = f" {reference.unit}" if reference.unit else ""
    if reference.low is not None and reference.high is not None:
        return f"{reference.low:g}–{reference.high:g}{unit}"
    if reference.high is not None:
        return f"below {reference.high:g}{unit}"
    if reference.low is not None:
        return f"above {reference.low:g}{unit}"
    return "unspecified"


def known_references() -> list[str]:
    """Every name that :func:`evaluate` can judge."""
    return sorted(set(VITAL_RANGES) | set(LAB_RANGES))
