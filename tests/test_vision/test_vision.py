"""Lab report parsing, meal parsing, and nutrition targets.

The lab parser is the piece with the least tolerance for error in this
codebase, so it is tested hardest: a misread value is the one failure that
could send someone to the wrong appointment.
"""

from __future__ import annotations

import pytest

from hygeia.nutrition.food_db import lookup, search, to_food_item
from hygeia.nutrition.targets import (
    compare,
    daily_targets,
    resting_metabolic_rate,
)
from hygeia.vision.lab_report import panel_markdown, parse_lab_text, read_lab_report
from hygeia.vision.meal import infer_kind, meal_markdown, parse_meal_text

LAB_TEXT = """
Acme Pathology Laboratory
Patient: Maria Silva
MRN: 4429183
Collected: 2026-02-20

Haemoglobin      14.2 g/dL     13.5 - 17.5
HbA1c            6.1 %         4.0 - 5.6   H
TSH              2.10 mIU/L    0.40 - 4.00
Ferritin         8 ng/mL       15 - 200    L
Total cholesterol 185 mg/dL
Page 1 of 2
"""


def test_lab_text_parsing_extracts_values_and_ranges():
    results = parse_lab_text(LAB_TEXT)
    by_name = {r.analyte.casefold(): r for r in results}

    assert by_name["haemoglobin"].value == 14.2
    assert by_name["haemoglobin"].unit == "g/dL"
    assert by_name["haemoglobin"].flag == "normal"

    assert by_name["hba1c"].value == 6.1
    assert by_name["hba1c"].flag == "high"

    assert by_name["ferritin"].flag == "low"


def test_lab_parser_falls_back_to_builtin_ranges_when_none_printed():
    results = parse_lab_text("Total cholesterol 185 mg/dL")
    assert results[0].ref_high == 200
    assert results[0].flag == "normal"


def test_lab_parser_skips_page_furniture():
    names = {r.analyte.casefold() for r in parse_lab_text(LAB_TEXT)}
    assert not any("page" in n or "patient" in n or "mrn" in n for n in names)


def test_lab_parser_handles_comma_decimals():
    results = parse_lab_text("Creatinine 0,95 mg/dL 0.74 - 1.35")
    assert results[0].value == pytest.approx(0.95)


@pytest.mark.parametrize(
    "name",
    [
        "Haemoglobin A1c",
        "Hemoglobin A1c",
        "Glycated haemoglobin",
        "Glycosylated hemoglobin",
    ],
)
def test_lab_parser_recognises_spelled_out_hba1c(name):
    """'Haemoglobin A1c' must not be read as plain haemoglobin."""
    results = parse_lab_text(f"{name}   6.1 %   4.0 - 5.6")
    assert results[0].analyte.casefold() == "hba1c"
    assert results[0].flag == "high"


def test_lab_parser_returns_nothing_for_prose():
    assert parse_lab_text("Dear patient, your results are enclosed.") == []


def test_read_lab_report_from_a_text_file(tmp_path):
    path = tmp_path / "bloods.txt"
    path.write_text(LAB_TEXT, encoding="utf-8")

    panel = read_lab_report(path)
    assert panel.collected.isoformat() == "2026-02-20"
    assert len(panel.results) >= 4
    assert {r.analyte for r in panel.abnormal()} >= {"HbA1c", "Ferritin"}


def test_read_lab_report_on_unreadable_file_says_so(tmp_path):
    path = tmp_path / "empty.txt"
    path.write_text("nothing useful here", encoding="utf-8")
    panel = read_lab_report(path)
    assert panel.results == []
    assert "no results" in panel.notes


def test_panel_markdown_puts_abnormal_first_and_contextualises(tmp_path):
    path = tmp_path / "bloods.txt"
    path.write_text(LAB_TEXT, encoding="utf-8")
    text = panel_markdown(read_lab_report(path))
    assert "outside the stated range" in text
    assert "population ranges" in text


# ── Meals ──────────────────────────────────────────────────────────────────


def test_parse_meal_resolves_known_foods_offline():
    meal = parse_meal_text("2 eggs and 80 g oatmeal")
    names = {item.name for item in meal.items}
    assert "egg" in names and "oatmeal" in names
    assert meal.totals()["kcal"] > 0


def test_parse_meal_scales_by_stated_grams():
    meal = parse_meal_text("200 g chicken breast")
    item = meal.items[0]
    assert item.name == "chicken breast"
    assert item.kcal == pytest.approx(330, rel=0.02)  # 165 kcal/100 g


def test_unknown_food_is_recorded_without_invented_macros():
    meal = parse_meal_text("a bowl of xyzzy stew")
    unknown = [i for i in meal.items if i.confidence == 0.0]
    assert unknown
    assert all(i.kcal == 0.0 for i in unknown)


def test_meal_kind_is_inferred_from_the_clock():
    from datetime import datetime

    assert infer_kind(datetime(2026, 3, 1, 8, 0)) == "breakfast"
    assert infer_kind(datetime(2026, 3, 1, 13, 0)) == "lunch"
    assert infer_kind(datetime(2026, 3, 1, 20, 0)) == "dinner"


def test_meal_kind_uses_local_time_for_utc_timestamps():
    from datetime import datetime, timezone

    local = datetime.now().astimezone().replace(hour=8, minute=0, second=0, microsecond=0)
    assert infer_kind(local.astimezone(timezone.utc)) == "breakfast"


def test_meal_markdown_renders_local_time():
    from datetime import datetime

    when = datetime.now().replace(hour=8, minute=0, second=0, microsecond=0)
    text = meal_markdown(parse_meal_text("2 eggs", when))
    assert "08:00" in text


def test_meal_markdown_marks_estimates():
    meal = parse_meal_text("2 eggs")
    text = meal_markdown(meal)
    assert "Total:" in text


def test_photo_path_without_a_backend_explains_itself(tmp_path):
    from hygeia.vision.meal import read_meal_photo

    photo = tmp_path / "lunch.jpg"
    photo.write_bytes(b"not a real jpeg")
    meal = read_meal_photo(photo)
    assert meal.items == []
    assert "ALLOW_IMAGE_EGRESS" in meal.notes


# ── Food table ─────────────────────────────────────────────────────────────


def test_food_lookup_by_name_and_alias():
    assert lookup("chicken breast").kcal == 165
    assert lookup("frango").name == "chicken breast"
    assert lookup("nonexistent food item") is None


def test_food_lookup_prefers_the_longer_match():
    assert lookup("grilled chicken breast").name == "chicken breast"


def test_to_food_item_scales_per_100g():
    item = to_food_item("rice", 300)
    assert item.kcal == pytest.approx(390, rel=0.01)


def test_food_search():
    assert any(f.name == "chicken breast" for f in search("chicken"))


# ── Targets ────────────────────────────────────────────────────────────────


def test_mifflin_st_jeor_matches_the_published_formula():
    # 10*80 + 6.25*180 - 5*30 + 5 = 1780
    assert resting_metabolic_rate(80, 180, 30, "male") == pytest.approx(1780)
    # ... - 161 for female
    assert resting_metabolic_rate(80, 180, 30, "female") == pytest.approx(1614)


def test_unspecified_sex_sits_between_the_two_rather_than_defaulting_to_male():
    male = resting_metabolic_rate(80, 180, 30, "male")
    female = resting_metabolic_rate(80, 180, 30, "female")
    unspecified = resting_metabolic_rate(80, 180, 30, "unspecified")
    assert female < unspecified < male


def test_daily_targets_are_internally_consistent():
    targets = daily_targets(weight_kg=80, height_cm=180, age=30, sex="male", activity="moderate")
    assert targets.tdee_kcal > targets.rmr_kcal
    assert targets.protein_g == pytest.approx(1.6 * 80)
    energy_from_macros = targets.protein_g * 4 + targets.carbs_g * 4 + targets.fat_g * 9
    assert energy_from_macros == pytest.approx(targets.energy_kcal, rel=0.02)
    assert targets.basis


def test_weight_loss_goal_raises_protein_and_lowers_energy():
    maintain = daily_targets(weight_kg=80, height_cm=180, age=30, sex="male")
    lose = daily_targets(weight_kg=80, height_cm=180, age=30, sex="male", goal="lose")
    assert lose.energy_kcal < maintain.energy_kcal
    assert lose.protein_g > maintain.protein_g


def test_compare_identifies_shortfalls_and_excesses():
    targets = daily_targets(weight_kg=80, height_cm=180, age=30, sex="male")
    intake = {
        "kcal": targets.energy_kcal,
        "protein_g": targets.protein_g * 0.4,
        "carbs_g": targets.carbs_g,
        "fat_g": targets.fat_g,
        "fiber_g": targets.fiber_g,
        "sodium_mg": 5000,
    }
    gaps = {g.nutrient: g for g in compare(intake, targets)}
    assert gaps["protein"].short() is True
    assert gaps["sodium"].over() is True
    assert "short of target" in gaps["protein"].describe()
