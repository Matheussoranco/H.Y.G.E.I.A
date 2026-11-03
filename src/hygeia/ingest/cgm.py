"""Continuous glucose monitor importer — Dexcom, FreeStyle Libre, Nightscout.

CGMs are the highest-frequency sensor most people carry: a reading every five
minutes, ~288 a day. They also disagree about units — Dexcom Clarity exports
mg/dL in the US and mmol/L elsewhere, and Nightscout stores mg/dL internally
regardless of what it displays. Getting that wrong is an eighteen-fold error,
so the unit is read from the column header rather than assumed.
"""

from __future__ import annotations

import csv
import io
import json
import logging
from pathlib import Path

from hygeia.ingest.base import Importer, ImportResult
from hygeia.ingest.normalize import normalize

logger = logging.getLogger(__name__)

SOURCE = "cgm"

# (column name fragment, unit) pairs, checked in order.
_GLUCOSE_COLUMNS = (
    ("glucose value (mg/dl)", "mg/dL"),
    ("glucose value (mmol/l)", "mmol/L"),
    ("historic glucose mg/dl", "mg/dL"),
    ("historic glucose mmol/l", "mmol/L"),
    ("scan glucose mg/dl", "mg/dL"),
    ("scan glucose mmol/l", "mmol/L"),
    ("glucose (mg/dl)", "mg/dL"),
    ("glucose (mmol/l)", "mmol/L"),
    ("sensor glucose (mg/dl)", "mg/dL"),
    ("glucose", ""),
)

_TIME_COLUMNS = (
    "timestamp (yyyy-mm-ddthh:mm:ss)",
    "device timestamp",
    "timestamp",
    "time",
    "date",
)


def _match(header: list[str], candidates) -> tuple[str, str] | None:
    lowered = {column.strip().lower(): column for column in header}
    for fragment, unit in candidates:
        for low, original in lowered.items():
            if fragment in low:
                return original, unit
    return None


def _match_time(header: list[str]) -> str | None:
    lowered = {column.strip().lower(): column for column in header}
    for candidate in _TIME_COLUMNS:
        for low, original in lowered.items():
            if candidate in low:
                return original
    return None


class CGMImporter(Importer):
    name = "cgm"
    description = "CGM exports: Dexcom Clarity, FreeStyle Libre, Nightscout entries"

    def sniff(self, path: Path) -> bool:
        suffix = path.suffix.lower()
        try:
            head = path.read_text(encoding="utf-8-sig", errors="replace")[:4096].lower()
        except OSError:
            return False
        if suffix == ".json":
            return '"sgv"' in head or '"dateString"'.lower() in head
        if suffix in {".csv", ".txt"}:
            return "glucose" in head
        return False

    def load(self, path: Path) -> ImportResult:
        path = Path(path)
        if path.suffix.lower() == ".json":
            return self._nightscout(path)
        return self._csv(path)

    def _csv(self, path: Path) -> ImportResult:
        result = ImportResult(source=SOURCE)
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError as exc:
            result.warnings.append(f"could not read {path}: {exc}")
            return result

        lines = text.splitlines(keepends=True)
        # Libre exports put a title line above the real header.
        start = 0
        for index, line in enumerate(lines[:5]):
            if any(token in line.lower() for token in ("glucose", "timestamp", "device")):
                start = index
                break

        reader = csv.DictReader(io.StringIO("".join(lines[start:])))
        header = [h for h in (reader.fieldnames or []) if h]
        if not header:
            result.warnings.append("no header row found")
            return result

        glucose = _match(header, _GLUCOSE_COLUMNS)
        time_column = _match_time(header)
        if glucose is None or time_column is None:
            result.warnings.append("no glucose/timestamp columns recognised")
            return result

        glucose_column, unit = glucose
        if not unit:
            unit = "mg/dL"
            result.warnings.append("glucose unit not stated in header; assuming mg/dL")

        for row in reader:
            raw = (row.get(glucose_column) or "").strip()
            if not raw:
                continue
            # Dexcom writes calibration and alert rows into the same column.
            if raw.lower() in {"low", "high"}:
                continue
            observation = normalize(
                "glucose",
                raw,
                unit,
                row.get(time_column),
                source=SOURCE,
                device=path.stem,
            )
            if observation is not None:
                result.observations.append(observation)
        return result

    def _nightscout(self, path: Path) -> ImportResult:
        result = ImportResult(source=SOURCE)
        try:
            entries = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            result.warnings.append(f"could not parse {path}: {exc}")
            return result
        if not isinstance(entries, list):
            result.warnings.append("expected a JSON array of Nightscout entries")
            return result

        for entry in entries:
            if not isinstance(entry, dict):
                continue
            value = entry.get("sgv", entry.get("glucose"))
            if value is None:
                continue
            # Nightscout stores sgv in mg/dL regardless of display units.
            observation = normalize(
                "glucose",
                value,
                "mg/dL",
                entry.get("dateString") or entry.get("date"),
                source=SOURCE,
                device=str(entry.get("device", "nightscout")),
                meta={"direction": entry.get("direction", "")},
            )
            if observation is not None:
                result.observations.append(observation)
        return result


def load(path: str | Path) -> ImportResult:
    """Parse a CGM export at ``path``."""
    return CGMImporter().load(Path(path))
