"""Apple Health importer — ``export.xml`` (or the ``export.zip`` around it).

Apple's export is one enormous XML document; a few years of watch data runs to
hundreds of megabytes and millions of ``<Record>`` elements. It is parsed with
``iterparse`` and each element is cleared after use, so memory stays flat
regardless of file size — ``ElementTree.parse`` on a real export will exhaust
RAM on a laptop.

Sleep needs reassembly: Apple writes one record per *stage transition*, not one
per night, so consecutive fragments are grouped back into sessions.
"""

from __future__ import annotations

import logging
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import BinaryIO
from xml.etree import ElementTree

from hygeia.core.records import SleepSession, Workout, try_parse_ts
from hygeia.ingest.base import Importer, ImportResult
from hygeia.ingest.normalize import convert, normalize

logger = logging.getLogger(__name__)

SOURCE = "apple_health"

# Records whose *type* maps to a canonical metric are handled by
# ``canonical_metric`` via the alias table. These are the ones whose Apple
# spelling does not follow the usual pattern.
_EXTRA_ALIASES = {
    "HKQuantityTypeIdentifierDietaryEnergyConsumed": "dietary_energy",
    "HKQuantityTypeIdentifierDietaryCarbohydrates": "carbs",
    "HKQuantityTypeIdentifierDietaryFatTotal": "fat",
    "HKQuantityTypeIdentifierDietaryFiber": "fiber",
    "HKQuantityTypeIdentifierDietarySodium": "sodium",
    "HKQuantityTypeIdentifierAppleExerciseTime": "exercise_minutes",
    "HKQuantityTypeIdentifierWalkingHeartRateAverage": "heart_rate",
    "HKQuantityTypeIdentifierLeanBodyMass": "lean_mass",
    "HKQuantityTypeIdentifierWaistCircumference": "waist",
    "HKQuantityTypeIdentifierBodyMassIndex": "bmi",
}

# Apple's sleep category values, split into "counts as asleep" and stage names.
_ASLEEP_STAGES = {
    "HKCategoryValueSleepAnalysisAsleep": "light",
    "HKCategoryValueSleepAnalysisAsleepUnspecified": "light",
    "HKCategoryValueSleepAnalysisAsleepCore": "light",
    "HKCategoryValueSleepAnalysisAsleepDeep": "deep",
    "HKCategoryValueSleepAnalysisAsleepREM": "rem",
}
_IN_BED = "HKCategoryValueSleepAnalysisInBed"
_AWAKE = "HKCategoryValueSleepAnalysisAwake"

# A gap longer than this starts a new night rather than extending the current
# one — naps and fragmented sleep would otherwise merge into a 20-hour night.
_SESSION_GAP = timedelta(hours=3)

_WORKOUT_KINDS = {
    "HKWorkoutActivityTypeRunning": "run",
    "HKWorkoutActivityTypeWalking": "walk",
    "HKWorkoutActivityTypeCycling": "ride",
    "HKWorkoutActivityTypeSwimming": "swim",
    "HKWorkoutActivityTypeTraditionalStrengthTraining": "strength",
    "HKWorkoutActivityTypeFunctionalStrengthTraining": "strength",
    "HKWorkoutActivityTypeHighIntensityIntervalTraining": "hiit",
    "HKWorkoutActivityTypeYoga": "yoga",
    "HKWorkoutActivityTypeElliptical": "elliptical",
    "HKWorkoutActivityTypeRowing": "row",
    "HKWorkoutActivityTypeHiking": "hike",
}


def _metric_name(type_name: str) -> str:
    """Strip Apple's prefix so the alias table can match it."""
    return _EXTRA_ALIASES.get(type_name, type_name)


@contextmanager
def _open_xml(path: Path) -> Iterator[BinaryIO]:
    """Yield a file object for export.xml, looking inside a zip if needed.

    Both the :class:`zipfile.ZipFile` and the inner member handle are held
    open for the duration of the ``with`` block and closed on exit — including
    the error paths — so a zip import can never leak an archive descriptor.
    """
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                if name.endswith("export.xml") and "cda" not in name.lower():
                    with archive.open(name) as handle:
                        yield handle
                    return
            raise FileNotFoundError(f"no export.xml inside {path}")
    else:
        with path.open("rb") as handle:
            yield handle


class AppleHealthImporter(Importer):
    name = "apple_health"
    description = "Apple Health export.xml / export.zip (iPhone, Apple Watch)"

    def sniff(self, path: Path) -> bool:
        if path.suffix.lower() == ".zip":
            try:
                with zipfile.ZipFile(path) as archive:
                    return any(n.endswith("export.xml") for n in archive.namelist())
            except zipfile.BadZipFile:
                return False
        if path.suffix.lower() != ".xml":
            return False
        try:
            with path.open("rb") as handle:
                head = handle.read(4096).decode("utf-8", "ignore")
        except OSError:
            return False
        return "HealthData" in head or "HKQuantityTypeIdentifier" in head

    def load(self, path: Path) -> ImportResult:
        result = ImportResult(source=SOURCE)
        sleep_fragments: list[tuple[datetime, datetime, str]] = []

        with _open_xml(Path(path)) as stream:
            try:
                for _, element in ElementTree.iterparse(stream, events=("end",)):
                    if element.tag == "Record":
                        self._record(element, result, sleep_fragments)
                    elif element.tag == "Workout":
                        self._workout(element, result)
                    if element.tag in {"Record", "Workout"}:
                        element.clear()
            except ElementTree.ParseError as exc:
                result.warnings.append(f"XML parse stopped early: {exc}")

        result.sleep = _assemble_sleep(sleep_fragments)
        return result

    # ── Element handlers ────────────────────────────────────────────────────

    def _record(
        self,
        element: ElementTree.Element,
        result: ImportResult,
        sleep_fragments: list[tuple[datetime, datetime, str]],
    ) -> None:
        type_name = element.get("type", "")
        if not type_name:
            return

        if type_name == "HKCategoryTypeIdentifierSleepAnalysis":
            stage = element.get("value", "")
            start = try_parse_ts(element.get("startDate"))
            end = try_parse_ts(element.get("endDate"))
            if start is not None and end is not None and end > start:
                sleep_fragments.append((start, end, stage))
            return

        observation = normalize(
            _metric_name(type_name),
            element.get("value"),
            element.get("unit", ""),
            element.get("startDate"),
            source=SOURCE,
            device=element.get("sourceName", ""),
        )
        if observation is None:
            result.note_unknown(type_name)
            return
        result.observations.append(observation)

    def _workout(self, element: ElementTree.Element, result: ImportResult) -> None:
        activity = element.get("workoutActivityType", "")
        duration = _as_float(element.get("duration"))
        duration_unit = element.get("durationUnit", "min")
        if duration and duration_unit != "min":
            duration = convert(duration, duration_unit, "min") or duration

        distance = _as_float(element.get("totalDistance"))
        distance_unit = element.get("totalDistanceUnit", "km")
        if distance and distance_unit != "km":
            distance = convert(distance, distance_unit, "km") or distance

        energy = _as_float(element.get("totalEnergyBurned"))
        energy_unit = element.get("totalEnergyBurnedUnit", "kcal")
        if energy and energy_unit != "kcal":
            energy = convert(energy, energy_unit, "kcal") or energy

        start = try_parse_ts(element.get("startDate"))
        if start is None:
            result.warnings.append("skipped Apple Health workout with invalid startDate")
            return

        result.workouts.append(
            Workout(
                kind=_WORKOUT_KINDS.get(activity, activity.replace("HKWorkoutActivityType", "")),
                start=start,
                duration_min=duration or 0.0,
                distance_km=distance,
                energy_kcal=energy,
                source=SOURCE,
            )
        )


def _as_float(value: str | None) -> float | None:
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


def _assemble_sleep(
    fragments: list[tuple[datetime, datetime, str]],
) -> list[SleepSession]:
    """Group stage fragments into nights and total the time in each stage."""
    if not fragments:
        return []

    fragments.sort(key=lambda item: item[0])
    groups: list[list[tuple[datetime, datetime, str]]] = [[fragments[0]]]
    for fragment in fragments[1:]:
        last_end = max(item[1] for item in groups[-1])
        if fragment[0] - last_end > _SESSION_GAP:
            groups.append([fragment])
        else:
            groups[-1].append(fragment)

    sessions: list[SleepSession] = []
    for group in groups:
        start = min(item[0] for item in group)
        end = max(item[1] for item in group)
        stage_hours = {"light": 0.0, "deep": 0.0, "rem": 0.0}
        awake = 0.0
        in_bed = 0.0
        for frag_start, frag_end, stage in group:
            hours = (frag_end - frag_start).total_seconds() / 3600.0
            if stage in _ASLEEP_STAGES:
                stage_hours[_ASLEEP_STAGES[stage]] += hours
            elif stage == _AWAKE:
                awake += hours
            elif stage == _IN_BED:
                in_bed += hours

        asleep = sum(stage_hours.values())
        if asleep <= 0.0:
            # Only InBed records for this night — the watch was not worn.
            # Report time in bed as the duration and leave stages unset rather
            # than inventing a sleep total.
            if in_bed <= 0.0:
                continue
            sessions.append(
                SleepSession(start=start, end=end, duration_h=round(in_bed, 3), source=SOURCE)
            )
            continue

        bed_total = in_bed if in_bed > 0 else asleep + awake
        sessions.append(
            SleepSession(
                start=start,
                end=end,
                duration_h=round(asleep, 3),
                efficiency=round(100.0 * asleep / bed_total, 1) if bed_total else None,
                deep_h=round(stage_hours["deep"], 3) or None,
                rem_h=round(stage_hours["rem"], 3) or None,
                light_h=round(stage_hours["light"], 3) or None,
                awake_h=round(awake, 3) or None,
                source=SOURCE,
            )
        )
    return sessions


def load(path: str | Path) -> ImportResult:
    """Parse an Apple Health export at ``path``."""
    return AppleHealthImporter().load(Path(path))
