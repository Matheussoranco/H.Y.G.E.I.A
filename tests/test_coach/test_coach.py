"""Insights, goals, the recommendation rules, and briefings."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from hygeia.coach.briefing import daily, weekly
from hygeia.coach.goals import create, goals_markdown, progress
from hygeia.coach.goals import review as review_goals
from hygeia.coach.insights import build as build_insights
from hygeia.coach.insights import insights_markdown
from hygeia.coach.plan import build as build_plan
from hygeia.coach.plan import load_context, plan_markdown
from hygeia.core.records import Medication

# ── Recommendation rules ───────────────────────────────────────────────────


def test_short_sleep_fires_a_sleep_recommendation(vault, series):
    vault.add_observations(series("sleep_duration", [5.5] * 20, unit="h"))
    titles = [r.title for r in build_plan(vault)]
    assert any("sleep" in t.lower() for t in titles)


def test_adequate_sleep_does_not_fire_it(vault, series):
    vault.add_observations(series("sleep_duration", [7.8] * 20, unit="h"))
    titles = [r.title.lower() for r in build_plan(vault)]
    assert not any("extra 30 minutes of sleep" in t for t in titles)


def test_low_activity_fires_a_walking_recommendation(vault, series):
    vault.add_observations(series("steps", [3000] * 20, unit="count"))
    assert any("walk" in r.title.lower() for r in build_plan(vault))


def test_elevated_bp_recommends_measuring_properly_not_treating(vault, series):
    vault.add_observations(series("systolic_bp", [142] * 10, unit="mmHg"))
    plan = build_plan(vault)
    bp = next((r for r in plan if "blood pressure" in r.title.lower()), None)
    assert bp is not None
    assert bp.category == "medical"
    joined = " ".join(bp.actions).lower()
    assert "clinician" in joined
    assert "do not change any medication" in joined


def test_empty_vault_suggests_importing_data(vault):
    plan = build_plan(vault)
    assert any("something to work with" in r.title.lower() for r in plan)


def test_recommendations_are_evidence_tagged_and_sorted(vault, series):
    vault.add_observations(series("sleep_duration", [5.5] * 20, unit="h"))
    vault.add_observations(series("steps", [3000] * 20, unit="count"))
    plan = build_plan(vault)
    assert plan
    assert all(
        r.evidence_level in {"strong", "moderate", "limited", "self-data", "expert-opinion"}
        for r in plan
    )
    order = {"strong": 0, "moderate": 1, "limited": 2, "self-data": 3, "expert-opinion": 4}
    levels = [order[r.evidence_level] for r in plan]
    assert levels == sorted(levels)


def test_plan_markdown_shows_the_evidence_tag(vault, series):
    vault.add_observations(series("sleep_duration", [5.5] * 20, unit="h"))
    text = plan_markdown(build_plan(vault))
    assert "Evidence:" in text


def test_plan_markdown_handles_no_recommendations():
    assert "No changes suggested" in plan_markdown([])


def test_load_context_summarises_daily_medians(vault, series):
    vault.add_observations(series("steps", [8000] * 10, unit="count"))
    context = load_context(vault)
    assert context.value("steps") == pytest.approx(8000)
    assert context.has("steps", 5) is True


# ── Insights ───────────────────────────────────────────────────────────────


def test_insights_pick_up_a_material_trend(vault, series):
    values = [55] * 21 + [66, 67, 65, 66, 68, 67, 66]
    vault.add_observations(series("resting_heart_rate", values, unit="bpm"))
    insights = build_insights(vault)
    assert any("resting heart rate" in i.title.lower() for i in insights)


def test_insight_build_forwards_the_window_to_anomaly_scan(vault, monkeypatch):
    seen: dict[str, int | None] = {}

    def fake_scan(vault=None, days=None):
        seen["days"] = days
        return {"personal": [], "reference": []}

    monkeypatch.setattr("hygeia.coach.insights.scan_anomalies", fake_scan)
    build_insights(vault, days=42)
    assert seen["days"] == 42


def test_insights_flag_a_refill(vault):
    vault.add_medication(
        Medication(name="metformin", schedule=["08:00"], units_per_dose=1, quantity_on_hand=3)
    )
    insights = build_insights(vault)
    assert any("running out" in i.title.lower() for i in insights)


def test_insights_are_ordered_by_severity(vault):
    vault.add_medication(
        Medication(name="metformin", schedule=["08:00"], units_per_dose=1, quantity_on_hand=3)
    )
    insights = build_insights(vault)
    rank = {"urgent": 0, "act": 1, "watch": 2, "info": 3}
    order = [rank[i.severity] for i in insights]
    assert order == sorted(order)


def test_insights_markdown_handles_empty():
    assert "Nothing stands out" in insights_markdown([])


def test_insights_markdown_does_not_repeat_the_evidence_verbatim(vault):
    """Several sources build the detail from the evidence; printing both stutters."""
    from hygeia.core.records import Insight

    same = "metformin: 3 units left, about 3 days"
    text = insights_markdown(
        [Insight(title="Running out", detail=same, evidence=[same], severity="act")]
    )
    assert text.count(same) == 1


def test_insights_markdown_keeps_evidence_that_adds_something():
    from hygeia.core.records import Insight

    text = insights_markdown(
        [Insight(title="T", detail="Steps are down.", evidence=["27 days of data"])]
    )
    assert "27 days of data" in text


# ── Goals ──────────────────────────────────────────────────────────────────


def test_create_goal_seeds_baseline_and_infers_direction(vault, series):
    vault.add_observations(series("sleep_duration", [6.0] * 20, unit="h"))
    goal = create("sleep_duration", 7.5, vault=vault)
    assert goal.baseline == pytest.approx(6.0)
    assert goal.direction == "increase"


def test_goal_direction_for_a_decrease(vault, series):
    vault.add_observations(series("weight", [80.0] * 20, unit="kg"))
    assert create("weight", 74.0, vault=vault).direction == "decrease"


def test_goal_progress_reports_no_data_distinctly(vault):
    goal = create("steps", 10000, vault=vault)
    report = progress(goal, vault)
    assert report.has_data() is False
    assert "no data" in report.summary


def test_goal_progress_measures_from_the_vault(vault, series):
    vault.add_observations(series("steps", [5000] * 20, unit="count"))
    goal = create("steps", 10000, vault=vault)
    vault.add_observations(series("steps", [10000] * 3, unit="count", source="later"))
    report = progress(goal, vault)
    assert report.has_data() is True


def test_goals_markdown_handles_none():
    assert "No active goals" in goals_markdown([])


def test_review_goals_covers_active_only(vault, series):
    vault.add_observations(series("steps", [5000] * 10, unit="count"))
    create("steps", 10000, by=date.today() + timedelta(days=30), vault=vault)
    assert len(review_goals(vault)) == 1


# ── Briefings ──────────────────────────────────────────────────────────────


def test_daily_briefing_renders_without_a_model(vault, series):
    vault.add_observations(series("steps", [8000] * 10, unit="count"))
    briefing = daily(vault)
    assert briefing.period == "day"
    assert briefing.headline
    assert briefing.markdown.startswith("# Today")
    assert "not medical advice" in briefing.markdown


def test_weekly_briefing_reports_daily_averages(vault, series):
    vault.add_observations(series("steps", [7000] * 14, unit="count"))
    briefing = weekly(vault)
    assert briefing.period == "week"
    assert "Daily average" in briefing.markdown
    # Seven days of 7000 steps is 7000/day, not 49000.
    assert briefing.metrics["steps"] == pytest.approx(7000, rel=0.01)


def test_weekly_briefing_averages_over_days_with_data(vault, series):
    vault.add_observations(series("steps", [6000] * 3, unit="count"))
    briefing = weekly(vault)
    # Three recorded days of 6000 steps is 6000/day, not 18000/7.
    assert briefing.metrics["steps"] == pytest.approx(6000, rel=0.01)


def test_briefing_on_empty_vault_is_still_valid(vault):
    briefing = daily(vault)
    assert briefing.markdown
    assert "No measurements recorded" in briefing.markdown
