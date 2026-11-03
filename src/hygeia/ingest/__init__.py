"""Ingest package — turn exports from sensors, phones and portals into records.

Usage is deliberately one call: ``ingest_file(path)`` sniffs the format, parses
it, derives the numeric series that trend analysis needs, and writes everything
to the vault, returning a summary of what landed.

Adding a device means adding an :class:`~hygeia.ingest.base.Importer` and
listing it in :data:`IMPORTERS`. Nothing else changes, because every importer
emits the same canonical records.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from hygeia.core.records import Meal, Observation, SleepSession, Workout
from hygeia.ingest.apple_health import AppleHealthImporter
from hygeia.ingest.base import Importer, ImportResult
from hygeia.ingest.cgm import CGMImporter
from hygeia.ingest.csv_import import CSVImporter
from hygeia.ingest.fhir import FHIRImporter
from hygeia.ingest.google_fit import GoogleFitImporter
from hygeia.ingest.normalize import canonical_unit, convert, normalize

logger = logging.getLogger(__name__)

# Order matters: the specific sniffers run before the generic ones, since a
# Dexcom export and a hand-written spreadsheet are both ".csv".
IMPORTERS: tuple[Importer, ...] = (
    AppleHealthImporter(),
    FHIRImporter(),
    CGMImporter(),
    GoogleFitImporter(),
    CSVImporter(),
)


def detect(path: str | Path) -> Importer | None:
    """Return the first importer that recognises ``path``."""
    target = Path(path)
    if not target.exists():
        return None
    for importer in IMPORTERS:
        try:
            if importer.sniff(target):
                return importer
        except Exception as exc:  # a bad sniff must not block the others
            logger.debug("%s sniff failed on %s: %s", importer.name, target, exc)
    return None


def load(path: str | Path) -> ImportResult:
    """Parse ``path`` with whichever importer recognises it."""
    target = Path(path)
    importer = detect(target)
    if importer is None:
        return ImportResult(
            source="unknown",
            warnings=[f"no importer recognised {target.name}"],
        )
    return importer.load(target)


def derive_observations(result: ImportResult) -> list[Observation]:
    """Emit numeric series from the structured records in a result.

    Sleep, workouts and meals are stored as rich objects because that is how a
    person reads them, but trends, baselines and correlations need flat
    ``(metric, value, time)`` rows. Deriving them here — once, at import —
    means every analysis path sees one uniform series regardless of whether the
    number came from a raw sensor sample or a reconstructed night's sleep.
    """
    out: list[Observation] = []

    def emit(metric: str, value: Any, when: Any, source: str, unit: str = "") -> None:
        if value is None:
            return
        observation = normalize(metric, value, unit, ts=when, source=source)
        if observation is not None:
            out.append(observation)

    for session in result.sleep:
        emit("sleep_duration", session.duration_h, session.start, session.source)
        emit("sleep_efficiency", session.efficiency, session.start, session.source)
        emit("deep_sleep", session.deep_h, session.start, session.source)
        emit("rem_sleep", session.rem_h, session.start, session.source)

    for workout in result.workouts:
        emit("exercise_minutes", workout.duration_min, workout.start, workout.source)
        emit("active_energy", workout.energy_kcal, workout.start, workout.source)
        emit("distance", workout.distance_km, workout.start, workout.source)

    for meal in result.meals:
        totals = meal.totals()
        emit("dietary_energy", totals["kcal"], meal.ts, meal.source)
        emit("protein", totals["protein_g"], meal.ts, meal.source)
        emit("carbs", totals["carbs_g"], meal.ts, meal.source)
        emit("fat", totals["fat_g"], meal.ts, meal.source)
        emit("fiber", totals["fiber_g"], meal.ts, meal.source)
        emit("sodium", totals["sodium_mg"], meal.ts, meal.source)

    for panel in result.labs:
        for entry in panel.results:
            emit(entry.analyte, entry.value, panel.collected, panel.source, entry.unit)

    return out


def ingest_file(path: str | Path, vault: Any = None) -> dict[str, Any]:
    """Parse ``path`` and write everything it yielded into the vault.

    Returns a summary dict rather than the raw result: callers (CLI, MCP) want
    to report what happened, and the parsed objects are already persisted.
    """
    if vault is None:
        from hygeia.vault.store import get_vault

        vault = get_vault()

    result = load(path)
    derived = derive_observations(result)

    added = vault.add_observations(result.observations)
    added += vault.add_observations(derived)
    for session in result.sleep:
        vault.add_sleep(session)
    for workout in result.workouts:
        vault.add_workout(workout)
    for meal in result.meals:
        vault.add_meal(meal)
    for panel in result.labs:
        vault.add_lab_panel(panel)

    return {
        "file": str(path),
        "source": result.source,
        "observations_parsed": len(result.observations) + len(derived),
        "observations_added": added,
        "duplicates_skipped": len(result.observations) + len(derived) - added,
        "sleep": len(result.sleep),
        "workouts": len(result.workouts),
        "meals": len(result.meals),
        "labs": len(result.labs),
        "unmapped_rows": result.skipped,
        "unknown_types": dict(sorted(result.unknown_types.items(), key=lambda kv: -kv[1])[:10]),
        "warnings": result.warnings,
    }


def ingest_directory(directory: str | Path, vault: Any = None) -> list[dict[str, Any]]:
    """Ingest every recognised file in a directory (non-recursive)."""
    summaries: list[dict[str, Any]] = []
    for path in sorted(Path(directory).iterdir()):
        if path.is_file() and detect(path) is not None:
            summaries.append(ingest_file(path, vault))
    return summaries


__all__ = [
    "IMPORTERS",
    "ImportResult",
    "Importer",
    "Meal",
    "Observation",
    "SleepSession",
    "Workout",
    "canonical_unit",
    "convert",
    "derive_observations",
    "detect",
    "ingest_directory",
    "ingest_file",
    "load",
    "normalize",
]
