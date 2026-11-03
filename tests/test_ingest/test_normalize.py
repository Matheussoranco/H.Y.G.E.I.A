"""Unit conversion and canonical normalisation."""

from __future__ import annotations

import pytest

from hygeia.ingest.normalize import canonical_unit, convert, normalize


@pytest.mark.parametrize(
    ("value", "src", "dst", "expected"),
    [
        (1.0, "lb", "kg", 0.45359237),
        (1.0, "mi", "km", 1.609344),
        (1000.0, "m", "km", 1.0),
        (0.95, "m", "cm", 95.0),
        (95.0, "cm", "m", 0.95),
        (3600.0, "s", "h", 1.0),
        (1.0, "kg", "kg", 1.0),
        (1000.0, "ml", "l", 1.0),
    ],
)
def test_multiplicative_conversions(value, src, dst, expected):
    assert convert(value, src, dst) == pytest.approx(expected)


def test_temperature_is_affine_not_multiplicative():
    assert convert(98.6, "F", "C") == pytest.approx(37.0, abs=0.01)
    assert convert(0.0, "C", "F") == pytest.approx(32.0)


def test_glucose_unit_conversion_is_the_18x_one():
    """mmol/L vs mg/dL is the error that matters most in this codebase."""
    assert convert(5.5, "mmol/L", "mg/dL") == pytest.approx(99.1, abs=0.1)
    assert convert(99.1, "mg/dL", "mmol/L") == pytest.approx(5.5, abs=0.01)


def test_unknown_conversion_returns_none():
    assert convert(1.0, "bananas", "kg") is None


def test_inverse_pair_is_derived():
    assert convert(1.0, "kg", "lb") == pytest.approx(2.2046, abs=0.001)


def test_canonical_unit_spellings():
    assert canonical_unit("Percent") == "%"
    assert canonical_unit("degC") == "°C"
    assert canonical_unit("mmHg") == "mmHg"
    assert canonical_unit("beats/min") == "bpm"


def test_normalize_converts_to_canonical_unit():
    observation = normalize("weight", 160.0, "lb", "2026-03-01")
    assert observation is not None
    assert observation.metric == "weight"
    assert observation.unit == "kg"
    assert observation.value == pytest.approx(72.57, abs=0.01)


def test_normalize_maps_vendor_spelling():
    observation = normalize("HKQuantityTypeIdentifierRestingHeartRate", 58, "count/min")
    assert observation is not None and observation.metric == "resting_heart_rate"


def test_count_per_minute_resolves_by_target_unit():
    """Apple writes both heart rate and respiratory rate in count/min."""
    breathing = normalize("respiratory_rate", 14.0, "count/min")
    assert breathing is not None
    assert breathing.unit == "breaths/min" and breathing.value == 14.0


def test_normalize_rejects_unknown_metric_without_raising():
    assert normalize("phlogiston", 1.0) is None


def test_normalize_rejects_non_numeric_value():
    assert normalize("weight", "not a number") is None


def test_unconvertible_unit_is_rejected_instead_of_corrupting_the_series():
    assert normalize("weight", 5.0, "bananas") is None


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
def test_nonfinite_values_are_rejected(value):
    assert normalize("weight", value, "kg") is None


def test_invalid_timestamp_is_rejected():
    assert normalize("weight", 70.0, "kg", "not a date") is None
