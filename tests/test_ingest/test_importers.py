"""The device connectors, against small synthetic exports.

Every fixture here is invented. No real health data appears in this repository.
"""

from __future__ import annotations

import json
from datetime import date

import pytest

from hygeia.core.records import LabPanel, LabResult
from hygeia.ingest import derive_observations, detect, ingest_file, load
from hygeia.ingest.apple_health import AppleHealthImporter
from hygeia.ingest.base import ImportResult
from hygeia.ingest.cgm import CGMImporter
from hygeia.ingest.csv_import import CSVImporter
from hygeia.ingest.fhir import FHIRImporter
from hygeia.ingest.google_fit import GoogleFitImporter

APPLE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<HealthData locale="en_GB">
  <Record type="HKQuantityTypeIdentifierStepCount" sourceName="iPhone" unit="count"
          startDate="2026-03-01 08:00:00 -0300" endDate="2026-03-01 08:10:00 -0300" value="1200"/>
  <Record type="HKQuantityTypeIdentifierRestingHeartRate" sourceName="Watch" unit="count/min"
          startDate="2026-03-01 07:00:00 -0300" endDate="2026-03-01 07:00:00 -0300" value="58"/>
  <Record type="HKQuantityTypeIdentifierBodyMass" sourceName="Scale" unit="lb"
          startDate="2026-03-01 06:00:00 -0300" endDate="2026-03-01 06:00:00 -0300" value="160"/>
  <Record type="HKQuantityTypeIdentifierUnicornSparkle" sourceName="Watch" unit="count"
          startDate="2026-03-01 06:00:00 -0300" endDate="2026-03-01 06:00:00 -0300" value="7"/>
  <Record type="HKCategoryTypeIdentifierSleepAnalysis"
          value="HKCategoryValueSleepAnalysisAsleepDeep"
          startDate="2026-03-01 00:00:00 -0300" endDate="2026-03-01 01:30:00 -0300"/>
  <Record type="HKCategoryTypeIdentifierSleepAnalysis"
          value="HKCategoryValueSleepAnalysisAsleepREM"
          startDate="2026-03-01 01:30:00 -0300" endDate="2026-03-01 03:00:00 -0300"/>
  <Record type="HKCategoryTypeIdentifierSleepAnalysis"
          value="HKCategoryValueSleepAnalysisAsleepCore"
          startDate="2026-03-01 03:00:00 -0300" endDate="2026-03-01 06:30:00 -0300"/>
  <Workout workoutActivityType="HKWorkoutActivityTypeRunning" duration="32.5" durationUnit="min"
           totalDistance="5.2" totalDistanceUnit="km" totalEnergyBurned="310"
           totalEnergyBurnedUnit="kcal" startDate="2026-03-01 18:00:00 -0300"/>
</HealthData>
"""


def _write(tmp_path, name: str, content: str):
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path


# ── Apple Health ───────────────────────────────────────────────────────────


def test_apple_health_parses_records_workouts_and_sleep(tmp_path):
    path = _write(tmp_path, "export.xml", APPLE_XML)
    assert AppleHealthImporter().sniff(path) is True

    result = load(path)
    metrics = {o.metric for o in result.observations}
    assert {"steps", "resting_heart_rate", "weight"} <= metrics

    weight = next(o for o in result.observations if o.metric == "weight")
    assert weight.unit == "kg" and 72.0 < weight.value < 73.0

    assert len(result.workouts) == 1
    assert result.workouts[0].kind == "run"
    assert result.workouts[0].distance_km == 5.2


def test_apple_health_reassembles_sleep_stages_into_one_night(tmp_path):
    result = load(_write(tmp_path, "export.xml", APPLE_XML))
    assert len(result.sleep) == 1
    night = result.sleep[0]
    assert night.duration_h == 6.5  # 1.5 deep + 1.5 REM + 3.5 core
    assert night.deep_h == 1.5
    assert night.rem_h == 1.5


def test_apple_health_records_unmapped_types_instead_of_dropping_silently(tmp_path):
    result = load(_write(tmp_path, "export.xml", APPLE_XML))
    assert result.skipped == 1
    assert "HKQuantityTypeIdentifierUnicornSparkle" in result.unknown_types


# ── CSV ────────────────────────────────────────────────────────────────────


def test_csv_wide_format(tmp_path):
    path = _write(
        tmp_path,
        "daily.csv",
        "date,steps,Resting Heart Rate,Weight (lb)\n"
        "2026-03-01,8000,58,160\n"
        "2026-03-02,9500,57,159.5\n",
    )
    result = CSVImporter().load(path)
    by_metric = {}
    for observation in result.observations:
        by_metric.setdefault(observation.metric, []).append(observation)
    assert len(by_metric["steps"]) == 2
    assert by_metric["weight"][0].unit == "kg"
    assert 72.0 < by_metric["weight"][0].value < 73.0


def test_csv_long_format(tmp_path):
    path = _write(
        tmp_path,
        "long.csv",
        "timestamp,metric,value,unit\n"
        "2026-03-01T08:00:00,steps,8000,count\n"
        "2026-03-01T07:00:00,rhr,58,bpm\n",
    )
    result = CSVImporter().load(path)
    assert {o.metric for o in result.observations} == {"steps", "resting_heart_rate"}


def test_csv_semicolon_delimiter_is_sniffed(tmp_path):
    path = _write(tmp_path, "semi.csv", "date;steps;weight\n2026-03-01;8000;72.5\n")
    result = CSVImporter().load(path)
    assert len(result.observations) == 2


def test_csv_reports_unrecognised_columns(tmp_path):
    path = _write(tmp_path, "odd.csv", "date,mystery_column\n2026-03-01,5\n")
    result = CSVImporter().load(path)
    assert result.observations == []
    assert "mystery_column" in result.unknown_types


def test_csv_handles_quoted_newlines(tmp_path):
    path = _write(
        tmp_path,
        "notes.csv",
        'timestamp,metric,value,unit,note\n'
        '2026-03-01T08:00:00,steps,8000,count,"first\nsecond"\n'
        "2026-03-01T09:00:00,weight,70,kg,ok\n",
    )
    result = CSVImporter().load(path)
    assert len(result.observations) == 2
    assert {o.metric for o in result.observations} == {"steps", "weight"}


# ── CGM ────────────────────────────────────────────────────────────────────


def test_cgm_reads_unit_from_the_header(tmp_path):
    """mg/dL vs mmol/L is an 18x error if assumed rather than read."""
    mgdl = _write(
        tmp_path,
        "dexcom.csv",
        "Timestamp (YYYY-MM-DDThh:mm:ss),Glucose Value (mg/dL)\n"
        "2026-03-01T08:00:00,110\n2026-03-01T08:05:00,115\n",
    )
    result = CGMImporter().load(mgdl)
    assert [o.value for o in result.observations] == [110.0, 115.0]

    mmol = _write(
        tmp_path,
        "libre.csv",
        "Device Timestamp,Historic Glucose mmol/L\n2026-03-01T08:00:00,6.1\n",
    )
    converted = CGMImporter().load(mmol)
    assert converted.observations[0].value == pytest.approx(109.9, abs=0.5)


def test_cgm_skips_dexcom_low_high_rows(tmp_path):
    path = _write(
        tmp_path,
        "dexcom.csv",
        "Timestamp (YYYY-MM-DDThh:mm:ss),Glucose Value (mg/dL)\n"
        "2026-03-01T08:00:00,Low\n2026-03-01T08:05:00,115\n",
    )
    result = CGMImporter().load(path)
    assert len(result.observations) == 1


def test_nightscout_json(tmp_path):
    path = _write(
        tmp_path,
        "entries.json",
        json.dumps([{"sgv": 104, "dateString": "2026-03-01T08:00:00Z", "direction": "Flat"}]),
    )
    result = CGMImporter().load(path)
    assert result.observations[0].metric == "glucose"
    assert result.observations[0].value == 104.0


def test_cgm_handles_quoted_newlines(tmp_path):
    path = _write(
        tmp_path,
        "dexcom.csv",
        'Timestamp (YYYY-MM-DDThh:mm:ss),Glucose Value (mg/dL),Note\n'
        '2026-03-01T08:00:00,110,"first\nsecond"\n'
        "2026-03-01T08:05:00,115,ok\n",
    )
    result = CGMImporter().load(path)
    assert [o.value for o in result.observations] == [110.0, 115.0]


# ── Google Fit / Health Connect ────────────────────────────────────────────


def test_health_connect_unwraps_quantity_objects(tmp_path):
    records = [
        {
            "recordType": "BloodGlucoseRecord",
            "level": {"inMilligramsPerDeciliter": 90},
            "time": "2026-03-01T08:00:00Z",
        },
        {
            "recordType": "BodyTemperatureRecord",
            "temperature": {"inCelsius": 37.2},
            "time": "2026-03-01T08:00:00Z",
        },
        {
            "recordType": "HydrationRecord",
            "volume": {"inLiters": 0.5},
            "time": "2026-03-01T08:00:00Z",
        },
        {
            "recordType": "DistanceRecord",
            "distance": {"inMeters": 1500},
            "time": "2026-03-01T08:00:00Z",
        },
        {
            "recordType": "ActiveCaloriesBurnedRecord",
            "energy": {"inKilocalories": 120},
            "time": "2026-03-01T08:00:00Z",
        },
        {
            "recordType": "WeightRecord",
            "weight": {"inKilograms": 70},
            "time": "2026-03-01T08:00:00Z",
        },
        {
            "recordType": "HeartRateRecord",
            "samples": [{"beatsPerMinute": 72, "time": "2026-03-01T08:00:00Z"}],
        },
    ]
    path = _write(tmp_path, "health_connect.json", json.dumps(records))
    result = GoogleFitImporter().load(path)
    by_metric = {o.metric: o for o in result.observations}

    assert by_metric["glucose"].value == 90.0
    assert by_metric["body_temperature"].value == pytest.approx(37.2)
    assert by_metric["water"].value == pytest.approx(0.5)
    assert by_metric["distance"].value == pytest.approx(1.5)
    assert by_metric["active_energy"].value == pytest.approx(120.0)
    assert by_metric["weight"].value == pytest.approx(70.0)
    assert by_metric["heart_rate"].value == pytest.approx(72.0)


def test_derived_lab_observations_keep_their_units():
    result = ImportResult(source="fhir")
    result.labs = [
        LabPanel(
            collected=date(2026, 2, 20),
            results=[
                LabResult(analyte="Glucose", value=5.5, unit="mmol/L"),
                LabResult(analyte="Sodium", value=140, unit="mmol/L"),
            ],
        )
    ]
    by_metric = {o.metric: o for o in derive_observations(result)}

    assert by_metric["glucose"].value == pytest.approx(99.1, abs=0.1)
    assert by_metric["glucose"].unit == "mg/dL"
    assert "sodium" not in by_metric


# ── FHIR ───────────────────────────────────────────────────────────────────

FHIR_BUNDLE = {
    "resourceType": "Bundle",
    "entry": [
        {
            "resource": {
                "resourceType": "Observation",
                "code": {"coding": [{"code": "8867-4", "display": "Heart rate"}]},
                "valueQuantity": {"value": 72, "unit": "bpm"},
                "effectiveDateTime": "2026-03-01T09:00:00Z",
            }
        },
        {
            "resource": {
                "resourceType": "Observation",
                "code": {"coding": [{"code": "85354-9", "display": "Blood pressure"}]},
                "effectiveDateTime": "2026-03-01T09:00:00Z",
                "component": [
                    {
                        "code": {"coding": [{"code": "8480-6"}]},
                        "valueQuantity": {"value": 118, "unit": "mmHg"},
                    },
                    {
                        "code": {"coding": [{"code": "8462-4"}]},
                        "valueQuantity": {"value": 76, "unit": "mmHg"},
                    },
                ],
            }
        },
        {
            "resource": {
                "resourceType": "Observation",
                "code": {"coding": [{"code": "4548-4", "display": "Hemoglobin A1c"}]},
                "valueQuantity": {"value": 5.4, "unit": "%"},
                "effectiveDateTime": "2026-02-20T09:00:00Z",
                "referenceRange": [{"low": {"value": 4.0}, "high": {"value": 5.6}}],
            }
        },
    ],
}


def test_fhir_splits_vitals_from_lab_analytes(tmp_path):
    path = _write(tmp_path, "bundle.json", json.dumps(FHIR_BUNDLE))
    assert FHIRImporter().sniff(path) is True

    result = FHIRImporter().load(path)
    metrics = {o.metric for o in result.observations}
    assert {"heart_rate", "systolic_bp", "diastolic_bp"} <= metrics

    assert len(result.labs) == 1
    hba1c = result.labs[0].get("HbA1c")
    assert hba1c is not None and hba1c.value == 5.4 and hba1c.flag == "normal"


# ── Dispatch ───────────────────────────────────────────────────────────────


def test_detect_picks_the_specific_importer_over_the_generic(tmp_path):
    cgm = _write(
        tmp_path,
        "dexcom.csv",
        "Timestamp (YYYY-MM-DDThh:mm:ss),Glucose Value (mg/dL)\n2026-03-01T08:00:00,110\n",
    )
    assert detect(cgm).name == "cgm"

    generic = _write(tmp_path, "plain.csv", "date,steps\n2026-03-01,8000\n")
    assert detect(generic).name == "csv"


def test_unrecognised_file_returns_a_warning_not_an_exception(tmp_path):
    path = _write(tmp_path, "notes.md", "# just some notes")
    result = load(path)
    assert result.total() == 0
    assert result.warnings


def test_ingest_file_is_idempotent(tmp_path, vault):
    """Re-importing the same export must not double-count."""
    path = _write(tmp_path, "export.xml", APPLE_XML)

    first = ingest_file(path, vault)
    assert first["observations_added"] > 0
    assert first["duplicates_skipped"] == 0

    second = ingest_file(path, vault)
    assert second["observations_added"] == 0
    assert second["duplicates_skipped"] == first["observations_added"]


def test_ingest_derives_series_from_structured_records(tmp_path, vault):
    """Sleep and workouts must also become numeric series for trend analysis."""
    ingest_file(_write(tmp_path, "export.xml", APPLE_XML), vault)
    assert vault.latest("sleep_duration") is not None
    assert vault.latest("exercise_minutes") is not None
    assert vault.latest("distance") is not None
