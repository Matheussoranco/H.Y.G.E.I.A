"""FHIR R4 importer — the format your clinic's patient portal exports.

Handles a ``Bundle`` of ``Observation`` resources, which is what "download my
records" produces almost everywhere. Resources are split two ways:

* codes that match a wearable-style vital become canonical observations;
* everything else with a value and a reference interval becomes a
  :class:`~hygeia.core.records.LabResult`, grouped into one
  :class:`~hygeia.core.records.LabPanel` per collection date.

That split is why a portal export lands in the same trend charts as the watch
data — a haemoglobin from the lab and a heart rate from the watch are both just
numbers on a timeline once they are here.
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

from hygeia.core.records import LabPanel, LabResult, local_date, try_parse_ts
from hygeia.ingest.base import Importer, ImportResult
from hygeia.ingest.normalize import normalize

logger = logging.getLogger(__name__)

SOURCE = "fhir"

# LOINC codes that correspond to canonical wearable-style metrics.
VITAL_LOINC: dict[str, str] = {
    "8867-4": "heart_rate",
    "40443-4": "resting_heart_rate",
    "8480-6": "systolic_bp",
    "8462-4": "diastolic_bp",
    "2708-6": "spo2",
    "59408-5": "spo2",
    "29463-7": "weight",
    "3141-9": "weight",
    "39156-5": "bmi",
    "41982-0": "body_fat",
    "8310-5": "body_temperature",
    "9279-1": "respiratory_rate",
    "2339-0": "glucose",
    "2345-7": "glucose",
    "41950-7": "steps",
    "56072-2": "vo2max",
    "56086-2": "waist",
}

# LOINC codes for lab analytes, with the display name HYGEIA uses.
LAB_LOINC: dict[str, str] = {
    "4548-4": "HbA1c",
    "718-7": "Haemoglobin",
    "789-8": "RBC",
    "6690-2": "WBC",
    "777-3": "Platelets",
    "2093-3": "Total cholesterol",
    "2085-9": "HDL cholesterol",
    "2089-1": "LDL cholesterol",
    "2571-8": "Triglycerides",
    "2160-0": "Creatinine",
    "3094-0": "Urea nitrogen",
    "33914-3": "eGFR",
    "1742-6": "ALT",
    "1920-8": "AST",
    "6768-6": "Alkaline phosphatase",
    "1975-2": "Bilirubin",
    "3016-3": "TSH",
    "3026-2": "Free T4",
    "2276-4": "Ferritin",
    "2132-9": "Vitamin B12",
    "62292-8": "Vitamin D (25-OH)",
    "1989-3": "Vitamin D (25-OH)",
    "2951-2": "Sodium",
    "2823-3": "Potassium",
    "17861-6": "Calcium",
    "2777-1": "Phosphate",
    "1751-7": "Albumin",
    "1988-5": "C-reactive protein",
    "2498-4": "Iron",
}


def _codings(resource: dict[str, Any]) -> list[dict[str, Any]]:
    code = resource.get("code") or {}
    codings = code.get("coding") or []
    return [c for c in codings if isinstance(c, dict)]


def _display(resource: dict[str, Any]) -> str:
    code = resource.get("code") or {}
    for coding in _codings(resource):
        if coding.get("display"):
            return str(coding["display"])
    return str(code.get("text") or "")


def _effective(resource: dict[str, Any]) -> Any:
    return (
        resource.get("effectiveDateTime")
        or resource.get("issued")
        or (resource.get("effectivePeriod") or {}).get("start")
    )


def _reference_range(resource: dict[str, Any]) -> tuple[float | None, float | None]:
    ranges = resource.get("referenceRange") or []
    if not ranges or not isinstance(ranges[0], dict):
        return None, None
    entry = ranges[0]
    low = (entry.get("low") or {}).get("value")
    high = (entry.get("high") or {}).get("value")
    return (
        float(low) if isinstance(low, (int, float)) else None,
        float(high) if isinstance(high, (int, float)) else None,
    )


class FHIRImporter(Importer):
    name = "fhir"
    description = "FHIR R4 Bundle of Observation resources (patient portal export)"

    def sniff(self, path: Path) -> bool:
        if path.suffix.lower() != ".json":
            return False
        try:
            head = path.read_text(encoding="utf-8", errors="replace")[:4096]
        except OSError:
            return False
        return '"resourceType"' in head and ("Bundle" in head or "Observation" in head)

    def load(self, path: Path) -> ImportResult:
        result = ImportResult(source=SOURCE)
        try:
            document = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            result.warnings.append(f"could not parse {path}: {exc}")
            return result

        resources = _collect_resources(document)
        if not resources:
            result.warnings.append("no Observation resources found")
            return result

        panels: dict[tuple[date, str], list[LabResult]] = defaultdict(list)
        for resource in resources:
            self._observation(resource, result, panels)

        for (collected, lab_name), results in sorted(panels.items()):
            for entry in results:
                entry.evaluate()
            result.labs.append(
                LabPanel(
                    collected=collected,
                    panel_name="Imported panel",
                    results=results,
                    lab_name=lab_name,
                    source=SOURCE,
                )
            )
        return result

    def _observation(
        self,
        resource: dict[str, Any],
        result: ImportResult,
        panels: dict[tuple[date, str], list[LabResult]],
    ) -> None:
        # Blood pressure arrives as one resource with two components.
        components = resource.get("component") or []
        if components:
            for component in components:
                if isinstance(component, dict):
                    merged = {**resource, **component}
                    merged.pop("component", None)
                    self._observation(merged, result, panels)
            return

        quantity = resource.get("valueQuantity") or {}
        value = quantity.get("value")
        if value is None:
            return
        unit = str(quantity.get("unit") or quantity.get("code") or "")
        when = _effective(resource)

        codes = [str(c.get("code")) for c in _codings(resource) if c.get("code")]
        display = _display(resource)

        # Vital sign?
        for code in codes:
            metric = VITAL_LOINC.get(code)
            if metric:
                observation = normalize(metric, value, unit, when, source=SOURCE)
                if observation is not None:
                    result.observations.append(observation)
                return

        # Try the display text against the alias table before giving up.
        observation = normalize(display, value, unit, when, source=SOURCE)
        if observation is not None:
            result.observations.append(observation)
            return

        # Otherwise treat it as a lab analyte.
        analyte = next((LAB_LOINC[c] for c in codes if c in LAB_LOINC), display)
        if not analyte:
            result.note_unknown("(unnamed Observation)")
            return

        low, high = _reference_range(resource)
        parsed_when = try_parse_ts(when)
        if parsed_when is None:
            result.warnings.append("skipped FHIR lab result with invalid effective date")
            return
        collected = local_date(parsed_when)
        performer = resource.get("performer") or []
        lab_name = ""
        if performer and isinstance(performer[0], dict):
            lab_name = str(performer[0].get("display", ""))

        panels[(collected, lab_name)].append(
            LabResult(
                analyte=analyte,
                value=float(value),
                unit=unit,
                ref_low=low,
                ref_high=high,
            )
        )


def _collect_resources(document: Any) -> list[dict[str, Any]]:
    """Pull Observation resources out of a Bundle, a list, or a bare resource."""
    if isinstance(document, list):
        out: list[dict[str, Any]] = []
        for item in document:
            out += _collect_resources(item)
        return out
    if not isinstance(document, dict):
        return []
    kind = document.get("resourceType")
    if kind == "Observation":
        return [document]
    if kind == "Bundle":
        out = []
        for entry in document.get("entry", []):
            if isinstance(entry, dict):
                out += _collect_resources(entry.get("resource"))
        return out
    return []


def load(path: str | Path) -> ImportResult:
    """Parse a FHIR bundle at ``path``."""
    return FHIRImporter().load(Path(path))
