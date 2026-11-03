"""Google importer — Fit REST datasets and Health Connect exports.

Android health data arrives in two unrelated shapes depending on where it came
from: the Fit REST API's bucket/dataset/point nesting with nanosecond epochs,
and Health Connect's flat list of typed records with ISO timestamps. Both are
handled here because from the user's side it is all "my phone's data".

Google reports distance in metres and energy in kilocalories; the normaliser
converts, so the canonical series stays in km.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from hygeia.core.records import SleepSession, try_parse_ts
from hygeia.ingest.base import Importer, ImportResult
from hygeia.ingest.normalize import normalize

logger = logging.getLogger(__name__)

SOURCE = "google_fit"

# Fit dataTypeName → (canonical metric, unit as Google reports it).
FIT_TYPES: dict[str, tuple[str, str]] = {
    "com.google.step_count.delta": ("steps", "count"),
    "com.google.step_count.cumulative": ("steps", "count"),
    "com.google.calories.expended": ("active_energy", "kcal"),
    "com.google.distance.delta": ("distance", "m"),
    "com.google.heart_rate.bpm": ("heart_rate", "bpm"),
    "com.google.heart_rate.resting": ("resting_heart_rate", "bpm"),
    "com.google.heart_minutes": ("exercise_minutes", "min"),
    "com.google.active_minutes": ("exercise_minutes", "min"),
    "com.google.weight": ("weight", "kg"),
    "com.google.body.fat.percentage": ("body_fat", "%"),
    "com.google.body.waist.circumference": ("waist", "m"),
    "com.google.oxygen_saturation": ("spo2", "%"),
    "com.google.blood_glucose": ("glucose", "mmol/L"),
    "com.google.body.temperature": ("body_temperature", "°C"),
    "com.google.respiratory_rate": ("respiratory_rate", "breaths/min"),
    "com.google.hydration": ("water", "L"),
    "com.google.nutrition.calories": ("dietary_energy", "kcal"),
}

# Health Connect recordType → (canonical metric, unit, field holding the value).
CONNECT_TYPES: dict[str, tuple[str, str, str]] = {
    "StepsRecord": ("steps", "count", "count"),
    "HeartRateRecord": ("heart_rate", "bpm", "beatsPerMinute"),
    "RestingHeartRateRecord": ("resting_heart_rate", "bpm", "beatsPerMinute"),
    "WeightRecord": ("weight", "kg", "weight"),
    "BodyFatRecord": ("body_fat", "%", "percentage"),
    "OxygenSaturationRecord": ("spo2", "%", "percentage"),
    "BloodGlucoseRecord": ("glucose", "mmol/L", "level"),
    "BodyTemperatureRecord": ("body_temperature", "°C", "temperature"),
    "RespiratoryRateRecord": ("respiratory_rate", "breaths/min", "rate"),
    "ActiveCaloriesBurnedRecord": ("active_energy", "kcal", "energy"),
    "DistanceRecord": ("distance", "m", "distance"),
    "HydrationRecord": ("water", "L", "volume"),
    "HeartRateVariabilityRmssdRecord": ("hrv", "ms", "heartRateVariabilityMillis"),
    "Vo2MaxRecord": ("vo2max", "mL/kg/min", "vo2MillilitersPerMinuteKilogram"),
}


def _point_value(point: dict[str, Any]) -> float | None:
    """Pull the first numeric value out of a Fit point's value array."""
    for entry in point.get("value", []):
        if not isinstance(entry, dict):
            continue
        for key in ("fpVal", "intVal"):
            if entry.get(key) is not None:
                try:
                    return float(entry[key])
                except (TypeError, ValueError):
                    return None
    return None


_QUANTITY_UNITS = {
    "inMilligramsPerDeciliter": "mg/dL",
    "inMmolPerLiter": "mmol/L",
    "inCelsius": "°C",
    "inFahrenheit": "°F",
    "inLiters": "L",
    "inMilliliters": "mL",
    "inMeters": "m",
    "inKilometers": "km",
    "inKilocalories": "kcal",
    "inKilograms": "kg",
    "inGrams": "g",
    "inPounds": "lb",
    "inMinutes": "min",
    "inSeconds": "s",
    "inMilliseconds": "ms",
}


def _quantity(value: Any, default_unit: str) -> tuple[float, str] | None:
    """Unwrap a Health Connect quantity object into ``(value, unit)``."""
    if isinstance(value, dict):
        for key, raw in value.items():
            if key == "unit":
                continue
            try:
                number = float(raw)
            except (TypeError, ValueError):
                continue
            unit = str(value.get("unit") or _QUANTITY_UNITS.get(key, default_unit))
            return number, unit
        return None
    try:
        return float(value), default_unit
    except (TypeError, ValueError):
        return None


class GoogleFitImporter(Importer):
    name = "google_fit"
    description = "Google Fit REST dataset JSON or Health Connect export JSON"

    def sniff(self, path: Path) -> bool:
        if path.suffix.lower() != ".json":
            return False
        try:
            head = path.read_text(encoding="utf-8", errors="replace")[:8192]
        except OSError:
            return False
        return "com.google." in head or "recordType" in head or "startTimeNanos" in head

    def load(self, path: Path) -> ImportResult:
        result = ImportResult(source=SOURCE)
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            result.warnings.append(f"could not parse {path}: {exc}")
            return result

        if isinstance(data, dict) and ("bucket" in data or "point" in data):
            self._fit(data, result)
        elif isinstance(data, list):
            self._health_connect(data, result)
        elif isinstance(data, dict) and isinstance(data.get("records"), list):
            self._health_connect(data["records"], result)
        else:
            result.warnings.append("unrecognised Google JSON layout")
        return result

    # ── Fit REST shape ──────────────────────────────────────────────────────

    def _fit(self, data: dict[str, Any], result: ImportResult) -> None:
        datasets: list[dict[str, Any]] = []
        for bucket in data.get("bucket", []):
            datasets += bucket.get("dataset", [])
        if "point" in data:
            datasets.append(data)

        for dataset in datasets:
            for point in dataset.get("point", []):
                type_name = point.get("dataTypeName", "")
                mapping = FIT_TYPES.get(type_name)
                if mapping is None:
                    result.note_unknown(type_name or "(no dataTypeName)")
                    continue
                metric, unit = mapping
                value = _point_value(point)
                if value is None:
                    continue
                observation = normalize(
                    metric,
                    value,
                    unit,
                    point.get("startTimeNanos") or point.get("startTimeMillis"),
                    source=SOURCE,
                    device=str(point.get("originDataSourceId", ""))[:60],
                )
                if observation is not None:
                    result.observations.append(observation)

    # ── Health Connect shape ────────────────────────────────────────────────

    def _health_connect(self, records: list[Any], result: ImportResult) -> None:
        for record in records:
            if not isinstance(record, dict):
                continue
            record_type = record.get("recordType") or record.get("type") or ""

            if record_type == "SleepSessionRecord":
                session = self._sleep(record)
                if session is not None:
                    result.sleep.append(session)
                continue

            mapping = CONNECT_TYPES.get(record_type)
            if mapping is None:
                result.note_unknown(record_type or "(no recordType)")
                continue
            metric, unit, field = mapping

            # HeartRateRecord carries a samples array rather than one value.
            samples = record.get("samples")
            if isinstance(samples, list) and samples:
                for sample in samples:
                    if not isinstance(sample, dict):
                        continue
                    quantity = _quantity(sample.get(field, sample.get("value")), unit)
                    if quantity is None:
                        continue
                    number, sample_unit = quantity
                    observation = normalize(
                        metric, number, sample_unit, sample.get("time"), source=SOURCE
                    )
                    if observation is not None:
                        result.observations.append(observation)
                continue

            quantity = _quantity(record.get(field, record.get("value")), unit)
            if quantity is None:
                continue
            number, record_unit = quantity
            observation = normalize(
                metric,
                number,
                record_unit,
                record.get("time") or record.get("startTime"),
                source=SOURCE,
            )
            if observation is not None:
                result.observations.append(observation)

    @staticmethod
    def _sleep(record: dict[str, Any]) -> SleepSession | None:
        start = record.get("startTime")
        end = record.get("endTime")
        if not start or not end:
            return None
        begin, finish = try_parse_ts(start), try_parse_ts(end)
        if begin is None or finish is None:
            return None
        hours = (finish - begin).total_seconds() / 3600.0
        if hours <= 0:
            return None

        stages = {"deep": 0.0, "rem": 0.0, "light": 0.0, "awake": 0.0}
        for stage in record.get("stages", []) or []:
            if not isinstance(stage, dict):
                continue
            name = str(stage.get("stage", "")).lower()
            stage_start = try_parse_ts(stage.get("startTime"))
            stage_end = try_parse_ts(stage.get("endTime"))
            if stage_start is None or stage_end is None:
                continue
            span = stage_end - stage_start
            span_h = span.total_seconds() / 3600.0
            for key in stages:
                if key in name:
                    stages[key] += span_h
                    break

        asleep = stages["deep"] + stages["rem"] + stages["light"]
        return SleepSession(
            start=begin,
            end=finish,
            duration_h=round(asleep or hours, 3),
            deep_h=round(stages["deep"], 3) or None,
            rem_h=round(stages["rem"], 3) or None,
            light_h=round(stages["light"], 3) or None,
            awake_h=round(stages["awake"], 3) or None,
            efficiency=round(100.0 * asleep / hours, 1) if asleep and hours else None,
            source=SOURCE,
        )


def load(path: str | Path) -> ImportResult:
    """Parse a Google Fit / Health Connect export at ``path``."""
    return GoogleFitImporter().load(Path(path))
