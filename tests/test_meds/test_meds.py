"""Medication adherence, refill forecasting and interaction flagging."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from hygeia.core.records import DoseEvent, Medication
from hygeia.meds.interactions import check, interactions_markdown
from hygeia.meds.schedule import adherence, due_today, refill


def _doses(medication_id: str, days: int, per_day: int, today: date) -> list[DoseEvent]:
    out = []
    for offset in range(days):
        day = today - timedelta(days=offset)
        for slot in range(per_day):
            out.append(
                DoseEvent(
                    medication_id=medication_id,
                    ts=datetime.combine(day, datetime.min.time()).replace(hour=8 + slot * 12),
                    taken=True,
                    scheduled_for=f"{8 + slot * 12:02d}:00",
                )
            )
    return out


def test_perfect_adherence():
    today = date(2026, 3, 30)
    medication = Medication(
        id="med_1", name="metformin", schedule=["08:00", "20:00"], started=date(2026, 3, 1)
    )
    report = adherence(medication, _doses("med_1", 30, 2, today), days=30, today=today)
    assert report.expected == 60
    assert report.taken == 60
    assert report.rate == 1.0
    assert report.good() is True
    assert report.current_streak == 30


def test_partial_adherence_is_reported_honestly():
    today = date(2026, 3, 30)
    medication = Medication(
        id="med_1", name="metformin", schedule=["08:00", "20:00"], started=date(2026, 3, 1)
    )
    report = adherence(medication, _doses("med_1", 15, 2, today), days=30, today=today)
    assert report.taken == 30 and report.expected == 60
    assert report.rate == pytest.approx(0.5)
    assert report.good() is False


def test_adherence_rate_never_exceeds_one():
    """Extra recorded doses are not more than full adherence."""
    today = date(2026, 3, 30)
    medication = Medication(id="med_1", name="x", schedule=["08:00"], started=today)
    report = adherence(medication, _doses("med_1", 5, 1, today), days=30, today=today)
    assert report.taken == 5 and report.expected == 1
    assert report.rate == 1.0


def test_adherence_only_counts_days_the_medication_was_active():
    """Adding a medication today must not report a month of missed doses."""
    today = date(2026, 3, 30)
    medication = Medication(
        id="med_1", name="new one", schedule=["08:00"], started=date(2026, 3, 28)
    )
    report = adherence(medication, _doses("med_1", 3, 1, today), days=30, today=today)
    assert report.expected == 3
    assert report.rate == 1.0


def test_adherence_for_inactive_medication():
    today = date(2026, 3, 30)
    medication = Medication(id="med_1", name="old", schedule=["08:00"], stopped=date(2026, 1, 1))
    report = adherence(medication, [], days=30, today=today)
    assert report.expected == 0
    assert "not active" in report.summary


def test_refill_forecast_and_reorder_flag():
    today = date(2026, 3, 1)
    medication = Medication(
        name="metformin", schedule=["08:00", "20:00"], units_per_dose=1.0, quantity_on_hand=60
    )
    report = refill(medication, today=today)
    assert report.units_per_day == 2.0
    assert report.days_left == pytest.approx(30.0)
    assert report.runs_out == date(2026, 3, 31)
    assert report.reorder_now is False

    low = Medication(
        name="metformin", schedule=["08:00", "20:00"], units_per_dose=1.0, quantity_on_hand=10
    )
    assert refill(low, today=today).reorder_now is True


def test_refill_is_honest_when_stock_is_unknown():
    report = refill(Medication(name="x", schedule=["08:00"]))
    assert report.days_left is None
    assert "not recorded" in report.summary


def test_refill_without_schedule_cannot_forecast():
    report = refill(Medication(name="x", quantity_on_hand=30))
    assert report.days_left is None
    assert "no schedule" in report.summary


def test_due_today_lists_only_unrecorded_slots():
    now = datetime.now().replace(hour=23, minute=0)
    medication = Medication(id="med_1", name="metformin", schedule=["08:00", "20:00"])
    taken = [
        DoseEvent(medication_id="med_1", ts=now.replace(hour=8), scheduled_for="08:00", taken=True)
    ]
    due = due_today([medication], taken, now=now)
    assert [d.at for d in due] == ["20:00"]
    assert due[0].overdue is True


# ── Interactions ───────────────────────────────────────────────────────────


def test_known_major_interaction_is_flagged():
    flags = check(["warfarin", "ibuprofen"])
    assert flags and flags[0].severity == "major"
    assert "pharmacist" in flags[0].message


def test_supplement_drug_interaction_is_flagged():
    flags = check(["sertraline", "St John's Wort"])
    assert any(f.severity == "major" for f in flags)


def test_alias_matching_works():
    assert check(["Coumadin", "fish oil"])
    assert check(["Synthroid", "calcium carbonate"])


def test_unrelated_medications_produce_no_flags():
    assert check(["paracetamol", "vitamin c"]) == []


def test_single_medication_cannot_interact_with_itself():
    assert check(["warfarin"]) == []


def test_flags_are_ordered_by_severity():
    flags = check(["warfarin", "ibuprofen", "metformin", "vitamin b12"])
    severities = [f.severity for f in flags]
    rank = {"major": 0, "moderate": 1, "minor": 2}
    assert severities == sorted(severities, key=lambda s: rank[s])


def test_clean_result_does_not_claim_safety():
    """The absence of a flag is not evidence of safety, and must not read as such."""
    text = interactions_markdown([])
    assert "not a complete" in text
    assert "cannot tell you a combination is safe" in text


def test_markdown_includes_the_do_not_act_caveat():
    text = interactions_markdown(check(["warfarin", "ibuprofen"]))
    assert "not instructions" in text
    assert "Do not stop" in text
