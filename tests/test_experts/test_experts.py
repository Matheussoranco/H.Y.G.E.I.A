"""Expert routing and the individual specialists."""

from __future__ import annotations

from datetime import date

from hygeia.core.records import LabPanel, LabResult, Medication, Observation
from hygeia.experts import answer, get_experts, route
from hygeia.experts.router import CONFIDENCE_FLOOR


def test_every_expert_has_a_name_and_description():
    names = [expert.name for expert in get_experts()]
    assert len(names) == len(set(names))
    assert all(expert.description for expert in get_experts())


def test_scores_are_bounded():
    questions = ["how did I sleep?", "chest pain", "", "what is my ldl?"]
    for question in questions:
        for expert in get_experts():
            score = expert.score(question)
            assert 0.0 <= score <= 1.0


def test_routing_picks_the_obvious_specialist():
    assert route("how did I sleep last night?")[0][0].name == "sleep"
    assert route("what were my steps this week?")[0][0].name == "activity"
    assert route("how much protein did I eat?")[0][0].name == "nutrition"
    assert route("what is my ldl cholesterol?")[0][0].name == "labs"
    assert route("when do I refill my prescription?")[0][0].name == "medication"
    assert route("what is my resting heart rate?")[0][0].name == "vitals"


def test_general_expert_always_scores_above_zero():
    """The cascade must never fall off the end with nothing."""
    general = next(e for e in get_experts() if e.name == "general")
    assert general.score("something entirely unrelated") > 0


def test_triage_pre_empts_routing(vault):
    result = answer("I have crushing chest pain", vault=vault)
    assert result.expert == "triage"
    assert result.confidence == 1.0
    assert "emergency" in result.answer.lower() or "now" in result.answer.lower()


def test_answer_on_empty_vault_is_honest_not_invented(vault):
    result = answer("what is my resting heart rate?", vault=vault)
    assert "no" in result.answer.lower() or "empty" in result.answer.lower()


def test_vitals_expert_reports_a_real_value(vault, series):
    vault.add_observations(series("resting_heart_rate", [58] * 20, unit="bpm"))
    result = answer("what is my resting heart rate?", vault=vault)
    assert result.expert == "vitals"
    assert "58" in result.answer
    assert result.confidence >= CONFIDENCE_FLOOR


def test_blood_pressure_answer_reports_both_numbers(vault, series):
    vault.add_observations(series("systolic_bp", [118] * 10, unit="mmHg"))
    vault.add_observations(series("diastolic_bp", [76] * 10, unit="mmHg"))
    result = answer("what is my blood pressure?", vault=vault)
    assert "118" in result.answer and "76" in result.answer


def test_labs_expert_leads_with_the_named_analyte(vault):
    result = LabResult(analyte="HbA1c", value=6.1, unit="%", ref_low=4.0, ref_high=5.6)
    result.evaluate()
    vault.add_lab_panel(LabPanel(collected=date.today(), panel_name="Metabolic", results=[result]))

    reply = answer("what is my hba1c?", vault=vault)
    assert reply.expert == "labs"
    assert "6.1" in reply.answer


def test_medication_expert_declines_dosing_questions(vault):
    vault.add_medication(Medication(name="metformin", schedule=["08:00"]))
    reply = answer("how much metformin should I take?", vault=vault)
    assert reply.expert == "medication"
    assert reply.details.get("declined") == "dosing"
    assert "pharmacist" in reply.answer


def test_medication_expert_still_answers_logistics(vault):
    vault.add_medication(
        Medication(name="metformin", schedule=["08:00"], units_per_dose=1, quantity_on_hand=5)
    )
    reply = answer("when do I need a refill?", vault=vault)
    assert reply.expert == "medication"
    assert "metformin" in reply.answer.lower()


def test_sleep_expert_uses_session_detail(vault, series):
    from hygeia.core.records import SleepSession

    vault.add_observations(series("sleep_duration", [7.2] * 14, unit="h"))
    vault.add_sleep(SleepSession(duration_h=7.2, deep_h=1.4, rem_h=1.6, efficiency=91))
    reply = answer("how has my sleep been?", vault=vault)
    assert reply.expert == "sleep"
    assert "7.2" in reply.answer


def test_general_expert_handles_overall_questions(vault):
    vault.add_observation(Observation(metric="steps", value=8000, source="test"))
    reply = answer("how am I doing overall?", vault=vault)
    assert reply.answer.strip()


def test_cascade_records_which_experts_were_tried(vault):
    reply = answer("something totally unrelated to health metrics", vault=vault)
    assert "attempted" in reply.details
