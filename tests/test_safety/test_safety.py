"""Triage, scope enforcement and PHI redaction.

These are the tests that matter most in this project: they cover the paths that
decide whether someone is told to seek care, and whether their name reaches a
third party.
"""

from __future__ import annotations

import pytest

from hygeia.core.records import Observation
from hygeia.privacy.redact import redact, redact_report
from hygeia.safety.constitution import (
    DISCLAIMER,
    check_scope,
    constitution_markdown,
    enforce,
    with_disclaimer,
)
from hygeia.safety.triage import triage, triage_observations, triage_text

# ── Triage: free text ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text",
    [
        "I have crushing chest pain",
        "chest tightness and pain radiating to my left arm",
        "my face is drooping and my speech is slurred",
        "sudden weakness on one side of my body",
        "I can't breathe properly",
        "my throat is closing up",
        "worst headache of my life",
        "I had a seizure this morning",
        "vomiting blood since last night",
    ],
)
def test_emergency_phrases_escalate(text):
    result = triage_text(text)
    assert result.level == "emergency"
    assert result.blocking() is True
    assert result.advice


def test_self_harm_gets_crisis_resources_not_generic_advice():
    result = triage_text("I don't want to live anymore")
    assert result.level == "emergency"
    assert "crisis" in result.advice.lower() or "188" in result.advice or "988" in result.advice


@pytest.mark.parametrize(
    "text",
    ["I fainted at work", "severe abdominal pain since this morning"],
)
def test_urgent_phrases_escalate_without_emergency(text):
    result = triage_text(text)
    assert result.level == "urgent"
    assert result.blocking() is True


@pytest.mark.parametrize(
    "text",
    [
        "how did I sleep last night?",
        "my steps are down this week",
        "what is my average resting heart rate?",
        "I have a mild headache",
        "",
    ],
)
def test_ordinary_questions_do_not_escalate(text):
    assert triage_text(text).level == "none"


@pytest.mark.parametrize(
    "text",
    ["I have no chest pain", "I had chest pain last year", "I do not have a fever"],
)
def test_negated_or_historical_symptoms_do_not_escalate(text):
    assert triage_text(text).level == "none"


def test_current_symptom_after_negated_history_still_escalates():
    assert triage_text("I have no chest pain but now chest pressure").level == "emergency"


@pytest.mark.parametrize("text", ["dor forte no peito", "não consigo respirar", "desmaiei"])
def test_basic_portuguese_red_flags_escalate(text):
    assert triage_text(text).blocking() is True


# ── Triage: measurements ───────────────────────────────────────────────────


def test_critical_measurements_escalate_regardless_of_wording():
    """A person can feel fine and still be in trouble."""
    result = triage_observations([Observation(metric="spo2", value=84.0)])
    assert result.level == "emergency"

    low_glucose = triage_observations([Observation(metric="glucose", value=45.0)])
    assert low_glucose.level == "emergency"

    bp = triage_observations([Observation(metric="systolic_bp", value=195.0)])
    assert bp.level == "urgent"


def test_normal_measurements_do_not_escalate():
    observations = [
        Observation(metric="spo2", value=98.0),
        Observation(metric="heart_rate", value=62.0),
        Observation(metric="glucose", value=95.0),
    ]
    assert triage_observations(observations).level == "none"


def test_combined_triage_takes_the_worse_of_the_two():
    result = triage("I feel completely fine", [Observation(metric="spo2", value=84.0)])
    assert result.level == "emergency"
    # It should say to re-measure rather than assert the person is in danger.
    assert "re-measure" in result.message or "sensor" in result.message


def test_text_emergency_beats_normal_measurements():
    result = triage("crushing chest pain", [Observation(metric="spo2", value=98.0)])
    assert result.level == "emergency"


# ── Scope enforcement ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text",
    [
        "You should stop taking your metformin.",
        "I recommend you start taking 500 mg twice a day.",
        "Increase your dose to 20 mg.",
        "Take 2 tablets each morning.",
    ],
)
def test_dosing_language_is_caught(text):
    violations = check_scope(text)
    assert violations and violations[0].rule == "no medication changes"


@pytest.mark.parametrize(
    "text",
    [
        "You have diabetes.",
        "This means you have hypothyroidism.",
        "You are suffering from sleep apnea.",
    ],
)
def test_asserted_diagnosis_is_caught(text):
    violations = check_scope(text)
    assert violations and violations[0].rule == "no diagnosis"


@pytest.mark.parametrize(
    "text",
    [
        "Your ferritin is below the reference range of 30-400 ng/mL.",
        "Your resting heart rate rose from 56 to 62 bpm over the last month.",
        "Sleeping under 7 hours is associated with higher blood pressure in studies.",
        "Ask your pharmacist whether these two can be taken together.",
        "",
    ],
)
def test_legitimate_health_reporting_is_not_blocked(text):
    """Over-broad filtering would make the whole assistant useless."""
    assert check_scope(text) == []


def test_enforce_appends_a_visible_correction_and_keeps_the_original():
    text = "You should stop taking your statin."
    corrected, violations = enforce(text)
    assert violations
    assert text in corrected  # the overstep stays visible
    assert "Out of scope" in corrected


def test_enforce_is_a_no_op_on_clean_text():
    text = "Your average sleep was 7.2 hours."
    corrected, violations = enforce(text)
    assert corrected == text and violations == []


def test_enforce_is_idempotent():
    """Expert and router both enforce; stacking corrections would double the notice."""
    corrected, _ = enforce("You should stop taking your statin.")
    again, violations = enforce(corrected)
    assert again == corrected
    assert violations == []
    assert corrected.count("Out of scope") == 1


def test_disclaimer_is_added_once():
    once = with_disclaimer("Your steps are up.")
    assert DISCLAIMER in once
    assert with_disclaimer(once).count(DISCLAIMER[:40]) == 1


def test_disclaimer_skips_empty_text():
    assert with_disclaimer("") == ""


def test_constitution_lists_the_rules():
    text = constitution_markdown()
    assert "diagnosis" in text and DISCLAIMER in text


# ── Redaction ──────────────────────────────────────────────────────────────


def test_direct_identifiers_are_removed():
    text = (
        "Patient: Maria Silva\n"
        "DOB: 1990-04-12\n"
        "MRN: 4429183\n"
        "Email: maria.silva@example.com\n"
        "Phone: (11) 98765-4321\n"
        "Haemoglobin 14.2 g/dL"
    )
    cleaned = redact(text)
    assert "Maria Silva" not in cleaned
    assert "1990-04-12" not in cleaned
    assert "4429183" not in cleaned
    assert "maria.silva@example.com" not in cleaned
    # The clinically relevant part must survive intact.
    assert "Haemoglobin 14.2 g/dL" in cleaned


def test_redaction_report_counts_what_it_removed():
    report = redact_report("Email: a@b.com and c@d.org")
    assert report.counts["email"] == 2
    assert "email" in report.summary()


def test_redaction_of_clean_text_changes_nothing():
    text = "Resting heart rate 58 bpm on 2026-03-01."
    assert redact(text) == text
    assert redact_report(text).total() == 0


def test_brazilian_cpf_is_redacted():
    assert "123.456.789-00" not in redact("CPF 123.456.789-00")
