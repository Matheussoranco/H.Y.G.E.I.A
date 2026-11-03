"""Generic CSV importer — the escape hatch for every device without a driver.

Two layouts are recognised automatically:

* **Long** — one row per reading: ``date, metric, value, unit``. This is what
  most export tools and database dumps produce.
* **Wide** — one row per day/time with a column per metric: ``date, steps,
  resting_heart_rate, weight``. This is what spreadsheets and Google Takeout's
  daily summaries produce.

Column names are matched through the same alias table as everything else, so
``RHR``, ``Resting Heart Rate`` and ``resting-heart-rate`` all work.
"""

from __future__ import annotations

import csv
import io
import logging
from pathlib import Path

from hygeia.core.metrics import canonical_metric
from hygeia.ingest.base import Importer, ImportResult
from hygeia.ingest.normalize import normalize

logger = logging.getLogger(__name__)

SOURCE = "csv"

_TIME_COLUMNS = {
    "date",
    "datetime",
    "time",
    "timestamp",
    "ts",
    "day",
    "start",
    "start_time",
    "recorded_at",
    "device timestamp",
    "data",  # pt-BR
}
_METRIC_COLUMNS = {"metric", "type", "name", "measurement", "field"}
_VALUE_COLUMNS = {"value", "val", "amount", "reading", "valor"}
_UNIT_COLUMNS = {"unit", "units", "uom"}


def _find(header: list[str], candidates: set[str]) -> str | None:
    for column in header:
        if column.strip().lower() in candidates:
            return column
    return None


def _sniff_dialect(sample: str) -> csv.Dialect | type[csv.Dialect]:
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        return csv.excel


class CSVImporter(Importer):
    name = "csv"
    description = "Generic CSV — long (date,metric,value) or wide (date,<metric columns>)"

    def sniff(self, path: Path) -> bool:
        return path.suffix.lower() in {".csv", ".tsv", ".txt"}

    def load(self, path: Path) -> ImportResult:
        result = ImportResult(source=SOURCE)
        path = Path(path)
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError as exc:
            result.warnings.append(f"could not read {path}: {exc}")
            return result

        if not text.strip():
            result.warnings.append("file is empty")
            return result

        dialect = _sniff_dialect(text[:4096])
        reader = csv.DictReader(io.StringIO(text), dialect=dialect)
        header = [h for h in (reader.fieldnames or []) if h]
        if not header:
            result.warnings.append("no header row found")
            return result

        time_column = _find(header, _TIME_COLUMNS)
        if time_column is None:
            # Fall back to the first column that parses as a date in row one.
            time_column = header[0]
            result.warnings.append(f"no obvious time column; assuming '{time_column}'")

        metric_column = _find(header, _METRIC_COLUMNS)
        value_column = _find(header, _VALUE_COLUMNS)

        if metric_column and value_column:
            self._long(
                reader,
                result,
                time_column,
                metric_column,
                value_column,
                _find(header, _UNIT_COLUMNS),
            )
        else:
            self._wide(reader, result, header, time_column)
        return result

    def _long(
        self,
        reader: csv.DictReader,
        result: ImportResult,
        time_column: str,
        metric_column: str,
        value_column: str,
        unit_column: str | None,
    ) -> None:
        for row in reader:
            metric = (row.get(metric_column) or "").strip()
            if not metric:
                continue
            observation = normalize(
                metric,
                row.get(value_column),
                (row.get(unit_column) or "") if unit_column else "",
                row.get(time_column),
                source=SOURCE,
            )
            if observation is None:
                result.note_unknown(metric)
            else:
                result.observations.append(observation)

    def _wide(
        self,
        reader: csv.DictReader,
        result: ImportResult,
        header: list[str],
        time_column: str,
    ) -> None:
        # Resolve metric columns once rather than per row: a year of daily data
        # is 365 rows × N columns of otherwise-repeated alias lookups.
        mapping: dict[str, str] = {}
        for column in header:
            if column == time_column:
                continue
            canonical = canonical_metric(_strip_unit(column))
            if canonical:
                mapping[column] = canonical
            else:
                result.note_unknown(column)

        if not mapping:
            result.warnings.append("no recognised metric columns")
            return

        for row in reader:
            timestamp = row.get(time_column)
            for column, canonical in mapping.items():
                raw = (row.get(column) or "").strip()
                if not raw:
                    continue
                observation = normalize(
                    canonical,
                    raw,
                    _unit_hint(column),
                    timestamp,
                    source=SOURCE,
                )
                if observation is not None:
                    result.observations.append(observation)


def _strip_unit(column: str) -> str:
    """``"Weight (kg)"`` → ``"Weight"`` so the alias table can match it."""
    return column.split("(")[0].strip()


def _unit_hint(column: str) -> str:
    """Pull a unit out of a column header like ``"Weight (lb)"``."""
    if "(" in column and ")" in column:
        return column[column.rfind("(") + 1 : column.rfind(")")].strip()
    return ""


def load(path: str | Path) -> ImportResult:
    """Parse a CSV of health data at ``path``."""
    return CSVImporter().load(Path(path))
