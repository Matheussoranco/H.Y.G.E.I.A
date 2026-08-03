"""The canonical metric catalogue."""

from __future__ import annotations

import pytest

from hygeia.core.metrics import (
    CUMULATIVE_METRICS,
    METRICS,
    aggregate_for,
    canonical_metric,
    format_value,
    label_for,
    metrics_in,
    spec_for,
    unit_for,
)


@pytest.mark.parametrize(
    ("spelling", "expected"),
    [
        ("resting_heart_rate", "resting_heart_rate"),
        ("Resting Heart Rate", "resting_heart_rate"),
        ("resting-heart-rate", "resting_heart_rate"),
        ("RestingHeartRate", "resting_heart_rate"),
        ("RHR", "resting_heart_rate"),
        ("HKQuantityTypeIdentifierRestingHeartRate", "resting_heart_rate"),
        ("step count", "steps"),
        ("bodyweight", "weight"),
        ("SpO2", "spo2"),
    ],
)
def test_canonical_metric_is_spelling_insensitive(spelling, expected):
    assert canonical_metric(spelling) == expected


def test_canonical_metric_rejects_unknown():
    assert canonical_metric("phlogiston level") is None
    assert canonical_metric("") is None


def test_every_metric_resolves_to_itself():
    for name in METRICS:
        assert canonical_metric(name) == name


def test_no_alias_collides_across_metrics():
    """Two *different* metrics claiming one alias would silently merge series."""
    seen: dict[str, str] = {}
    for spec in METRICS.values():
        for alias in (spec.name, *spec.aliases):
            squashed = "".join(c for c in alias.lower() if c.isalnum())
            owner = seen.setdefault(squashed, spec.name)
            assert owner == spec.name, f"'{alias}' claimed by both {owner} and {spec.name}"


def test_units_and_labels():
    assert unit_for("weight") == "kg"
    assert unit_for("resting_heart_rate") == "bpm"
    assert unit_for("nonexistent") == ""
    assert label_for("resting_heart_rate") == "Resting heart rate"
    assert label_for("made_up_thing") == "Made up thing"


def test_format_value_uses_metric_precision():
    assert format_value("resting_heart_rate", 58.4) == "58 bpm"
    assert format_value("weight", 72.456) == "72.46 kg"
    assert format_value("unknown_metric", 1.5) == "1.5"


def test_aggregation_distinguishes_counts_from_states():
    assert aggregate_for("steps") == "sum"
    assert aggregate_for("heart_rate") == "mean"
    assert "steps" in CUMULATIVE_METRICS
    assert "heart_rate" not in CUMULATIVE_METRICS


def test_spec_and_categories():
    spec = spec_for("resting_heart_rate")
    assert spec is not None and spec.direction == "lower_better"
    assert "steps" in metrics_in("activity")
