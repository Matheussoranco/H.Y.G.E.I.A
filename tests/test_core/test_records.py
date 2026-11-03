"""Record dataclasses and timestamp parsing."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from hygeia.core.records import (
    Basket,
    FoodItem,
    Goal,
    LabPanel,
    LabResult,
    Meal,
    Medication,
    ShoppingItem,
    TriageResult,
    local_date,
    new_id,
    parse_date,
    parse_ts,
    to_dict,
    try_parse_ts,
)


def test_new_id_is_prefixed_and_unique():
    first, second = new_id("obs"), new_id("obs")
    assert first.startswith("obs_") and first != second


@pytest.mark.parametrize(
    "raw",
    [
        "2026-03-01 07:14:02 -0300",
        "2026-03-01T07:14:02",
        "2026-03-01T07:14:02Z",
        "2026-03-01",
        datetime(2026, 3, 1, 7, 14, 2),
        date(2026, 3, 1),
    ],
)
def test_parse_ts_handles_real_export_formats(raw):
    parsed = parse_ts(raw)
    assert parsed.year == 2026 and parsed.month == 3 and parsed.day == 1


def test_parse_ts_handles_epoch_scales():
    """Google writes nanoseconds, others milliseconds or seconds."""
    seconds = parse_ts(1_772_000_000)
    millis = parse_ts(1_772_000_000_000)
    nanos = parse_ts(1_772_000_000_000_000_000)
    assert seconds.year == millis.year == nanos.year


def test_parse_ts_falls_back_rather_than_raising():
    assert isinstance(parse_ts("not a date at all"), datetime)
    assert isinstance(parse_ts(""), datetime)


def test_try_parse_ts_rejects_invalid_input_without_fabricating_now():
    assert try_parse_ts("not a date at all") is None
    assert try_parse_ts(float("nan")) is None


def test_parse_date_keeps_the_calendar_day():
    assert parse_date("2026-03-01") == date(2026, 3, 1)
    assert parse_date(date(2026, 3, 1)) == date(2026, 3, 1)
    assert parse_date("01/03/2026") == date(2026, 3, 1)
    assert parse_date("not a date") is None


def test_local_date_uses_the_requested_calendar():
    plus_ten = timezone(timedelta(hours=10))
    instant = datetime(2026, 2, 28, 14, 0, tzinfo=timezone.utc)
    assert local_date(instant, plus_ten) == date(2026, 3, 1)
    assert local_date(instant, timezone.utc) == date(2026, 2, 28)


def test_serialized_timestamps_are_utc():
    data = to_dict(Meal())
    assert data["ts"].endswith("Z")


def test_to_dict_is_json_safe():
    meal = Meal(items=[FoodItem(name="egg", kcal=72)])
    data = to_dict(meal)
    assert isinstance(data["ts"], str)
    assert data["items"][0]["name"] == "egg"


def test_meal_totals_scale_by_quantity():
    meal = Meal(
        items=[
            FoodItem(name="egg", quantity=2, kcal=72, protein_g=6.3),
            FoodItem(name="oats", quantity=1, kcal=150, protein_g=5.0),
        ]
    )
    totals = meal.totals()
    assert totals["kcal"] == pytest.approx(294.0)
    assert totals["protein_g"] == pytest.approx(17.6)


def test_lab_result_evaluate_sets_flag():
    assert LabResult(value=5.0, ref_low=6.0, ref_high=10.0).evaluate() == "low"
    assert LabResult(value=12.0, ref_low=6.0, ref_high=10.0).evaluate() == "high"
    assert LabResult(value=8.0, ref_low=6.0, ref_high=10.0).evaluate() == "normal"
    assert LabResult(value=8.0).evaluate() == "unknown"


def test_lab_panel_abnormal_and_lookup():
    panel = LabPanel(
        results=[
            LabResult(analyte="HbA1c", value=6.1, ref_low=4.0, ref_high=5.6),
            LabResult(analyte="TSH", value=2.0, ref_low=0.4, ref_high=4.0),
        ]
    )
    for result in panel.results:
        result.evaluate()
    assert [r.analyte for r in panel.abnormal()] == ["HbA1c"]
    assert panel.get("hba1c") is not None
    assert panel.get("missing") is None


def test_medication_activity_and_daily_units():
    medication = Medication(
        name="metformin",
        schedule=["08:00", "20:00"],
        units_per_dose=1.0,
        started=date(2026, 1, 1),
        stopped=date(2026, 6, 1),
    )
    assert medication.active(date(2026, 3, 1)) is True
    assert medication.active(date(2025, 12, 1)) is False
    assert medication.active(date(2026, 7, 1)) is False
    assert medication.daily_units() == 2.0


def test_goal_progress_is_clamped():
    goal = Goal(metric="weight", target=70.0, baseline=80.0)
    assert goal.progress(80.0) == 0.0
    assert goal.progress(75.0) == pytest.approx(0.5)
    assert goal.progress(70.0) == 1.0
    assert goal.progress(60.0) == 1.0


def test_basket_total_and_budget():
    basket = Basket(
        items=[ShoppingItem(name="a", est_price=10.0, quantity=2)],
        budget=15.0,
    )
    assert basket.total() == 20.0
    assert basket.over_budget() is True


def test_triage_blocking_levels():
    assert TriageResult(level="emergency").blocking() is True
    assert TriageResult(level="urgent").blocking() is True
    assert TriageResult(level="routine").blocking() is False
    assert TriageResult(level="none").blocking() is False
