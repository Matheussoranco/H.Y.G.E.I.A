"""The SQLite vault and the unified timeline."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from hygeia.core.records import (
    DoseEvent,
    FoodItem,
    Goal,
    LabPanel,
    LabResult,
    Meal,
    Medication,
    Observation,
    SleepSession,
    Symptom,
    Workout,
)
from hygeia.vault.timeline import Timeline, summarise


def test_add_and_query_observations(vault, series):
    vault.add_observations(series("steps", [8000, 9000, 7000]))
    stored = vault.observations(metric="steps")
    assert [o.value for o in stored] == [8000, 9000, 7000]
    assert vault.latest("steps").value == 7000


def test_duplicate_observations_are_ignored(vault):
    observation = Observation(metric="weight", value=72.5, unit="kg", source="test")
    assert vault.add_observation(observation) == 1
    # Same metric/timestamp/value/source — a re-import, not a second weigh-in.
    twin = Observation(metric="weight", value=72.5, unit="kg", ts=observation.ts, source="test")
    assert vault.add_observation(twin) == 0
    assert len(vault.observations(metric="weight")) == 1


def test_distinct_values_at_the_same_time_are_both_kept(vault):
    when = datetime(2026, 3, 1, 8, 0, 0)
    vault.add_observation(Observation(metric="weight", value=72.5, ts=when, source="a"))
    vault.add_observation(Observation(metric="weight", value=72.9, ts=when, source="a"))
    assert len(vault.observations(metric="weight")) == 2


def test_time_filters(vault, series):
    vault.add_observations(series("steps", [1, 2, 3, 4, 5]))
    recent = vault.observations(metric="steps", since=datetime.now() - timedelta(days=1.5))
    assert len(recent) == 2


def test_metrics_and_stats(vault, series):
    vault.add_observations(series("steps", [1, 2]))
    vault.add_observations(series("weight", [70.0]))
    assert vault.metrics() == {"steps": 2, "weight": 1}
    stats = vault.stats()
    assert stats["observations"] == 3 and stats["metrics"] == 2


def test_documents_round_trip_through_json(vault):
    meal = Meal(kind="lunch", items=[FoodItem(name="rice", kcal=130)], notes="test")
    vault.add_meal(meal)
    loaded = vault.meals()
    assert len(loaded) == 1
    assert loaded[0].kind == "lunch"
    assert loaded[0].items[0].name == "rice"
    assert isinstance(loaded[0].ts, datetime)


def test_lab_panel_round_trip_preserves_dates_and_flags(vault):
    panel = LabPanel(
        collected=date(2026, 2, 20),
        panel_name="CBC",
        results=[LabResult(analyte="HbA1c", value=6.1, ref_low=4.0, ref_high=5.6, flag="high")],
    )
    vault.add_lab_panel(panel)
    loaded = vault.lab_panels()[0]
    assert loaded.collected == date(2026, 2, 20)
    assert loaded.abnormal()[0].analyte == "HbA1c"


def test_sleep_workout_symptom_round_trip(vault):
    vault.add_sleep(SleepSession(duration_h=7.5, deep_h=1.2))
    vault.add_workout(Workout(kind="run", duration_min=30.0, distance_km=5.0))
    vault.add_symptom(Symptom(name="headache", severity=4))
    assert vault.sleep_sessions()[0].duration_h == 7.5
    assert vault.workouts()[0].kind == "run"
    assert vault.symptoms()[0].name == "headache"


def test_medication_active_filter(vault):
    vault.add_medication(Medication(name="current", schedule=["08:00"]))
    vault.add_medication(Medication(name="stopped", schedule=["08:00"], stopped=date(2020, 1, 1)))
    assert len(vault.medications()) == 2
    assert [m.name for m in vault.medications(active_only=True)] == ["current"]


def test_goals_active_filter(vault):
    vault.add_goal(Goal(metric="steps", target=10000))
    vault.add_goal(Goal(metric="weight", target=70, status="met"))
    assert len(vault.goals()) == 2
    assert len(vault.goals(active_only=True)) == 1


def test_put_replaces_by_id(vault):
    goal = Goal(metric="steps", target=8000)
    vault.add_goal(goal)
    goal.target = 10000
    vault.add_goal(goal)
    assert len(vault.goals()) == 1
    assert vault.goals()[0].target == 10000


def test_delete_document(vault):
    goal = Goal(metric="steps", target=8000)
    vault.add_goal(goal)
    assert vault.delete("goal", goal.id) is True
    assert vault.goals() == []


# ── Timeline ───────────────────────────────────────────────────────────────


def test_summarise_sums_counts_and_averages_states():
    observations = [
        Observation(metric="steps", value=1000),
        Observation(metric="steps", value=2000),
        Observation(metric="heart_rate", value=60),
        Observation(metric="heart_rate", value=80),
    ]
    totals = summarise(observations)
    assert totals["steps"] == 3000  # a count accumulates
    assert totals["heart_rate"] == 70  # a state averages


def test_timeline_merges_record_types_chronologically(vault):
    today = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)
    vault.add_sleep(
        SleepSession(start=today.replace(hour=1), end=today.replace(hour=8), duration_h=7.0)
    )
    vault.add_meal(
        Meal(ts=today.replace(hour=13), kind="lunch", items=[FoodItem(name="rice", kcal=200)])
    )
    vault.add_workout(Workout(start=today.replace(hour=18), kind="run", duration_min=30))

    events = Timeline(vault).day(today.date())
    assert [e.kind for e in events] == ["sleep", "meal", "workout"]


def test_timeline_excludes_raw_observations_by_default(vault, series):
    vault.add_observations(series("heart_rate", [60] * 5))
    timeline = Timeline(vault)
    assert timeline.day(date.today()) == []
    assert timeline.events(include_observations=True) != []


def test_timeline_sorts_lab_events_with_timezone_aware_events(vault):
    """A date-only lab panel must not compare as a naive datetime."""
    vault.add_meal(Meal(kind="lunch", items=[FoodItem(name="rice", kcal=200)]))
    vault.add_lab_panel(
        LabPanel(collected=date.today(), results=[LabResult(analyte="HbA1c", value=5.4)])
    )
    events = Timeline(vault).events()
    assert {event.kind for event in events} == {"meal", "lab"}
    assert all(event.ts.tzinfo is not None for event in events)


def test_timeline_day_includes_a_panel_collected_today(vault):
    vault.add_lab_panel(
        LabPanel(collected=date.today(), results=[LabResult(analyte="HbA1c", value=5.4)])
    )
    assert any(event.kind == "lab" for event in Timeline(vault).day(date.today()))


def test_timeline_markdown_renders_local_time(vault):
    when = datetime.now().replace(hour=13, minute=5, second=0, microsecond=0)
    vault.add_meal(Meal(ts=when, kind="lunch", items=[FoodItem(name="rice", kcal=200)]))
    text = Timeline(vault).markdown(on=when.date())
    assert "13:05" in text


def test_reopening_migrates_date_only_document_timestamps(tmp_path):
    from hygeia.vault.store import Vault

    path = tmp_path / "legacy.db"
    first = Vault(path)
    first.add_lab_panel(
        LabPanel(collected=date.today(), results=[LabResult(analyte="HbA1c", value=5.4)])
    )
    first._conn.execute("UPDATE documents SET ts = ?", (date.today().isoformat(),))
    first._conn.commit()
    first.close()

    reopened = Vault(path)
    try:
        row = reopened._conn.execute("SELECT ts FROM documents").fetchone()
        assert row["ts"].endswith("Z")
        assert any(event.kind == "lab" for event in Timeline(reopened).day(date.today()))
    finally:
        reopened.close()


def test_daily_totals(vault):
    now = datetime.now()
    vault.add_observations(
        [
            Observation(metric="steps", value=4000, ts=now.replace(hour=9)),
            Observation(metric="steps", value=3000, ts=now.replace(hour=18)),
        ]
    )
    assert Timeline(vault).daily_totals(now.date())["steps"] == 7000


def test_dose_events_round_trip(vault):
    vault.add_dose(DoseEvent(medication_id="med_1", taken=True, scheduled_for="08:00"))
    doses = vault.doses()
    assert len(doses) == 1 and doses[0].scheduled_for == "08:00"
