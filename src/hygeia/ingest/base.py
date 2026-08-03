"""Importer protocol and the shape every connector returns.

An import is never all-or-nothing. A 400 MB Apple Health export contains
record types HYGEIA has no metric for, rows with missing units, and the
occasional malformed timestamp. :class:`ImportResult` therefore carries both
what was understood and what was not — an importer that silently drops a
quarter of the file is worse than one that says so.
"""

from __future__ import annotations

import abc
from dataclasses import dataclass, field
from pathlib import Path

from hygeia.core.records import LabPanel, Meal, Observation, SleepSession, Workout


@dataclass
class ImportResult:
    """Everything one file yielded, plus an honest account of what it didn't."""

    source: str = ""
    observations: list[Observation] = field(default_factory=list)
    sleep: list[SleepSession] = field(default_factory=list)
    workouts: list[Workout] = field(default_factory=list)
    meals: list[Meal] = field(default_factory=list)
    labs: list[LabPanel] = field(default_factory=list)
    skipped: int = 0
    """Rows recognised as data but not mappable to a canonical metric."""
    unknown_types: dict[str, int] = field(default_factory=dict)
    """Unmapped type names and their counts — the roadmap for new metrics."""
    warnings: list[str] = field(default_factory=list)

    def total(self) -> int:
        """Number of records that will be written to the vault."""
        return (
            len(self.observations)
            + len(self.sleep)
            + len(self.workouts)
            + len(self.meals)
            + len(self.labs)
        )

    def note_unknown(self, type_name: str) -> None:
        self.skipped += 1
        self.unknown_types[type_name] = self.unknown_types.get(type_name, 0) + 1

    def merge(self, other: ImportResult) -> ImportResult:
        """Fold another result into this one (for multi-file imports)."""
        self.observations += other.observations
        self.sleep += other.sleep
        self.workouts += other.workouts
        self.meals += other.meals
        self.labs += other.labs
        self.skipped += other.skipped
        self.warnings += other.warnings
        for name, count in other.unknown_types.items():
            self.unknown_types[name] = self.unknown_types.get(name, 0) + count
        return self

    def summary(self) -> str:
        parts = []
        for label, items in (
            ("observations", self.observations),
            ("sleep nights", self.sleep),
            ("workouts", self.workouts),
            ("meals", self.meals),
            ("lab panels", self.labs),
        ):
            if items:
                parts.append(f"{len(items)} {label}")
        head = ", ".join(parts) or "nothing recognised"
        tail = f" · {self.skipped} rows skipped" if self.skipped else ""
        return f"{self.source}: {head}{tail}"


class Importer(abc.ABC):
    """A connector that turns one exported file into an :class:`ImportResult`."""

    name: str = "base"
    description: str = ""

    @abc.abstractmethod
    def sniff(self, path: Path) -> bool:
        """Cheap check: does this file look like ours? Read headers, not all of it."""

    @abc.abstractmethod
    def load(self, path: Path) -> ImportResult:
        """Parse the file. Must not raise on malformed rows — collect warnings."""
