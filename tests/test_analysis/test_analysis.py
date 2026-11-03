"""Statistics, trends, anomalies, correlations and reference ranges."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from hygeia.analysis.anomaly import check_reference, detect
from hygeia.analysis.correlate import correlate
from hygeia.analysis.reference import evaluate, range_for
from hygeia.analysis.stats import (
    correlation_strength,
    mad,
    median,
    pearson,
    percent_change,
    quantile,
    robust_z,
    rolling,
    spearman,
    stdev,
    theil_sen,
)
from hygeia.analysis.trends import daily_series, trend
from hygeia.core.records import Observation

# ── stats ──────────────────────────────────────────────────────────────────


def test_median_and_mean_edge_cases():
    assert median([]) == 0.0
    assert median([3, 1, 2]) == 2
    assert median([4, 1, 3, 2]) == 2.5


def test_mad_is_robust_to_an_outlier():
    clean = [10, 10, 10, 10, 10]
    dirty = [10, 10, 10, 10, 1000]
    assert mad(clean) == 0.0
    # One wild value moves σ enormously but MAD barely at all.
    assert stdev(dirty) > 400
    assert mad(dirty) == 0.0


def test_robust_z_falls_back_when_mad_is_zero():
    assert robust_z(20, [10, 10, 10, 10]) == 0.0  # no spread at all
    assert robust_z(20, [10, 11, 12, 13]) > 2.0


def test_theil_sen_ignores_an_outlier_least_squares_would_chase():
    xs = list(range(10))
    ys = [2.0 * x for x in xs]
    ys[5] = 1000.0
    assert theil_sen(xs, ys) == pytest.approx(2.0, abs=0.01)


def test_theil_sen_handles_degenerate_input():
    assert theil_sen([], []) == 0.0
    assert theil_sen([1], [1]) == 0.0
    assert theil_sen([1, 1, 1], [1, 2, 3]) == 0.0


def test_correlations():
    xs = [1, 2, 3, 4, 5]
    assert pearson(xs, [2, 4, 6, 8, 10]) == pytest.approx(1.0)
    assert pearson(xs, [10, 8, 6, 4, 2]) == pytest.approx(-1.0)
    assert pearson([1, 1, 1], [1, 2, 3]) == 0.0
    # Monotone but curved: Spearman sees it, Pearson understates it.
    assert spearman(xs, [1, 4, 9, 16, 25]) == pytest.approx(1.0)


def test_quantile_and_rolling_and_percent_change():
    assert quantile([1, 2, 3, 4], 0.5) == 2.5
    assert rolling([1, 2, 3], 2) == [1.0, 1.5, 2.5]
    assert percent_change(100, 110) == pytest.approx(10.0)
    assert percent_change(0, 5) == 0.0


def test_correlation_strength_labels():
    assert correlation_strength(0.8) == "strong"
    assert correlation_strength(-0.55) == "moderate"
    assert correlation_strength(0.1) == "negligible"


# ── trends ─────────────────────────────────────────────────────────────────


def test_daily_series_sums_counts_and_averages_states():
    now = datetime.now()
    steps = [
        Observation(metric="steps", value=1000, ts=now),
        Observation(metric="steps", value=2000, ts=now),
    ]
    assert list(daily_series(steps).values()) == [3000]

    hr = [
        Observation(metric="heart_rate", value=60, ts=now),
        Observation(metric="heart_rate", value=80, ts=now),
    ]
    assert list(daily_series(hr).values()) == [70]


def test_trend_refuses_to_call_a_trend_from_too_few_days(series):
    result = trend(series("resting_heart_rate", [55, 56, 57]), "resting_heart_rate")
    assert result.direction == "insufficient"
    assert "too few" in result.summary


def test_trend_detects_a_real_rise_and_judges_direction(series):
    values = [55] * 21 + [64, 65, 66, 65, 67, 66, 65]
    result = trend(series("resting_heart_rate", values), "resting_heart_rate")
    assert result.direction == "rising"
    # Rising resting heart rate is the wrong way.
    assert result.better is False
    assert result.change_pct > 10


def test_trend_calls_noise_stable(series):
    values = [55, 56, 55, 54, 56, 55, 55, 56, 54, 55, 56, 55, 54, 55]
    result = trend(series("resting_heart_rate", values), "resting_heart_rate")
    assert result.direction == "stable"


def test_trend_judges_a_good_direction_as_better(series):
    values = [6000] * 21 + [9000, 9500, 9200, 9400, 9600, 9300, 9500]
    result = trend(series("steps", values), "steps")
    assert result.direction == "rising" and result.better is True


# ── anomalies ──────────────────────────────────────────────────────────────


def test_detect_flags_a_genuine_outlier(series):
    values = [55] * 20 + [95]
    found = detect(series("resting_heart_rate", values), "resting_heart_rate")
    assert found and found[0].direction == "high"
    assert found[0].value == 95


def test_detect_needs_enough_history(series):
    found = detect(series("resting_heart_rate", [55, 56, 95]), "resting_heart_rate")
    assert found == []


def test_detect_returns_nothing_for_a_flat_series(series):
    assert detect(series("resting_heart_rate", [55] * 20), "resting_heart_rate") == []


def test_check_reference_uses_latest_value(vault):
    vault.add_observation(Observation(metric="spo2", value=91.0, unit="%"))
    breaches = check_reference(vault)
    assert any(b.metric == "spo2" and b.status in {"low", "borderline"} for b in breaches)


# ── reference ranges ───────────────────────────────────────────────────────


def test_evaluate_classifies_against_the_range():
    assert evaluate("systolic_bp", 115).status == "normal"
    assert evaluate("systolic_bp", 125).status == "borderline"
    assert evaluate("systolic_bp", 160).status == "high"
    assert evaluate("spo2", 85).status == "low"


def test_evaluate_is_honest_about_unknown_measurements():
    assessment = evaluate("phlogiston", 1.0)
    assert assessment.status == "unknown"
    assert "no reference range" in assessment.message


def test_evaluate_does_not_apply_a_lab_range_to_dietary_units():
    """Dietary sodium is mg; the serum range is mmol/L — different measurements."""
    dietary = evaluate("sodium", 2500.0, unit="mg")
    assert dietary.status == "unknown"
    serum = evaluate("sodium", 140.0, unit="mmol/L")
    assert serum.status == "normal"


def test_evaluate_converts_a_compatible_unit_before_comparing():
    """5.0 mmol/L is 90 mg/dL, not a value of 5 against a 70–99 range."""
    assessment = evaluate("glucose", 5.0, unit="mmol/L")
    assert assessment.status == "normal"
    assert assessment.value == pytest.approx(90.1, abs=0.1)


def test_sex_specific_range_is_withheld_when_sex_is_unspecified():
    """Picking one arbitrarily would mislabel the result."""
    assert range_for("ferritin", sex="unspecified") is None
    assert range_for("ferritin", sex="female") is not None
    assert range_for("ferritin", sex="male").low == 30


def test_reference_message_explains_rather_than_alarms():
    assessment = evaluate("bmi", 27.0)
    assert assessment.status == "borderline"
    assert "population screen" in (assessment.range.note or "")


# ── correlation ────────────────────────────────────────────────────────────


def _daily(metric: str, values: list[float], offset_days: int = 0) -> list[Observation]:
    start = datetime.now() - timedelta(days=len(values) - 1 + offset_days)
    return [
        Observation(metric=metric, value=v, ts=start + timedelta(days=i))
        for i, v in enumerate(values)
    ]


def test_correlate_finds_a_strong_association():
    sleep = [6, 7, 8, 6, 7, 8, 6, 7, 8, 6, 7, 8]
    hr = [62, 59, 56, 62, 59, 56, 62, 59, 56, 62, 59, 56]
    result = correlate(_daily("sleep_duration", sleep), _daily("resting_heart_rate", hr))
    assert result.r < -0.9
    assert result.meaningful() is True
    assert "association" in result.caveat().lower() or "cause" in result.caveat().lower()


def test_correlate_refuses_with_too_little_overlap():
    result = correlate(_daily("sleep_duration", [7, 8]), _daily("resting_heart_rate", [60, 58]))
    assert result.n < 10
    assert result.meaningful() is False
    assert "not enough" in result.summary
