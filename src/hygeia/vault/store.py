"""The health vault — a local SQLite store for everything HYGEIA knows.

Two shapes, chosen for how the data is actually queried:

* ``observations`` is a real relational table. It is the hot path — trends,
  baselines and anomaly detection scan millions of numeric rows filtered by
  metric and time, and that wants an index, not JSON parsing.
* ``documents`` holds the richer records (meals, lab panels, sleep, workouts,
  medications, doses, symptoms, goals, insights) as JSON keyed by kind and
  timestamp. These are read in small batches and their shape evolves, so
  paying the schema-migration cost for each would buy nothing.

Imports are idempotent: a unique index over (metric, ts, value, source,
device) means re-importing the same Apple Health export twice does not
double your step count — which is otherwise the single most common way a
quantified-self dataset silently corrupts itself.

The same index is also what eats *legitimate* duplicates: two readings that
agree on every column are treated as one re-imported row. Including
``device`` narrows that (same value from watch and phone are both kept);
readings that still collide — same metric, same second, same value, same
source *and* device — are genuinely indistinguishable at the second
precision this vault stores, so they stay deduplicated rather than
double-counted.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import sqlite3
import threading
from collections.abc import Iterable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from hygeia.core.records import (
    DoseEvent,
    FoodItem,
    Goal,
    Insight,
    LabPanel,
    LabResult,
    Meal,
    Medication,
    Observation,
    SleepSession,
    Symptom,
    Workout,
    canonical_ts,
    parse_date,
    parse_ts,
    to_dict,
)

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS observations (
    id      TEXT PRIMARY KEY,
    metric  TEXT NOT NULL,
    value   REAL NOT NULL,
    unit    TEXT NOT NULL DEFAULT '',
    ts      TEXT NOT NULL,
    source  TEXT NOT NULL DEFAULT 'manual',
    device  TEXT NOT NULL DEFAULT '',
    meta    TEXT NOT NULL DEFAULT '{}'
);
-- v2 includes device: same value from two devices (watch + phone) is two
-- readings, not a re-import. The v1 index is dropped so old databases
-- migrate on open (executescript runs inside the vault lock at init).
DROP INDEX IF EXISTS ux_observation;
CREATE UNIQUE INDEX IF NOT EXISTS ux_observation_v2
    ON observations(metric, ts, value, source, device);
CREATE INDEX IF NOT EXISTS ix_observation_metric_ts
    ON observations(metric, ts);

CREATE TABLE IF NOT EXISTS documents (
    id    TEXT PRIMARY KEY,
    kind  TEXT NOT NULL,
    ts    TEXT NOT NULL,
    data  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_document_kind_ts ON documents(kind, ts);
"""


def _iso(value: datetime | date | str | None) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return canonical_ts(value).isoformat(timespec="seconds").replace("+00:00", "Z")
    if isinstance(value, date):
        return _iso(datetime(value.year, value.month, value.day))
    if isinstance(value, str) and len(value.strip()) == 10:
        parsed = parse_date(value)
        if parsed is not None:
            return _iso(parsed)
    return str(value)


def _opt_date(value: Any) -> date | None:
    if not value:
        return None
    return parse_date(value)


# ---------------------------------------------------------------------------
# Document rebuilders — JSON back into dataclasses
# ---------------------------------------------------------------------------


def _meal_from(data: dict[str, Any]) -> Meal:
    return Meal(
        id=data.get("id", ""),
        ts=parse_ts(data.get("ts")),
        kind=data.get("kind", "snack"),
        items=[FoodItem(**item) for item in data.get("items", [])],
        notes=data.get("notes", ""),
        photo_path=data.get("photo_path", ""),
        source=data.get("source", "manual"),
    )


def _lab_from(data: dict[str, Any]) -> LabPanel:
    return LabPanel(
        id=data.get("id", ""),
        collected=_opt_date(data.get("collected")) or date.today(),
        panel_name=data.get("panel_name", ""),
        results=[LabResult(**r) for r in data.get("results", [])],
        lab_name=data.get("lab_name", ""),
        ordering_provider=data.get("ordering_provider", ""),
        source=data.get("source", "manual"),
        notes=data.get("notes", ""),
    )


def _sleep_from(data: dict[str, Any]) -> SleepSession:
    fields = {k: v for k, v in data.items() if k not in {"start", "end"}}
    return SleepSession(start=parse_ts(data.get("start")), end=parse_ts(data.get("end")), **fields)


def _workout_from(data: dict[str, Any]) -> Workout:
    fields = {k: v for k, v in data.items() if k != "start"}
    return Workout(start=parse_ts(data.get("start")), **fields)


def _medication_from(data: dict[str, Any]) -> Medication:
    fields = {k: v for k, v in data.items() if k not in {"started", "stopped"}}
    return Medication(
        started=_opt_date(data.get("started")),
        stopped=_opt_date(data.get("stopped")),
        **fields,
    )


def _dose_from(data: dict[str, Any]) -> DoseEvent:
    fields = {k: v for k, v in data.items() if k != "ts"}
    return DoseEvent(ts=parse_ts(data.get("ts")), **fields)


def _symptom_from(data: dict[str, Any]) -> Symptom:
    fields = {k: v for k, v in data.items() if k != "ts"}
    return Symptom(ts=parse_ts(data.get("ts")), **fields)


def _goal_from(data: dict[str, Any]) -> Goal:
    fields = {k: v for k, v in data.items() if k not in {"by", "created"}}
    return Goal(
        by=_opt_date(data.get("by")),
        created=_opt_date(data.get("created")) or date.today(),
        **fields,
    )


def _insight_from(data: dict[str, Any]) -> Insight:
    fields = {k: v for k, v in data.items() if k != "ts"}
    return Insight(ts=parse_ts(data.get("ts")), **fields)


_REBUILD = {
    "meal": _meal_from,
    "lab": _lab_from,
    "sleep": _sleep_from,
    "workout": _workout_from,
    "medication": _medication_from,
    "dose": _dose_from,
    "symptom": _symptom_from,
    "goal": _goal_from,
    "insight": _insight_from,
}

# Which field carries each document kind's sort timestamp.
_TS_FIELD = {
    "meal": "ts",
    "lab": "collected",
    "sleep": "start",
    "workout": "start",
    "medication": "started",
    "dose": "ts",
    "symptom": "ts",
    "goal": "created",
    "insight": "ts",
}


class Vault:
    """Local health store. One SQLite file, no server, no network."""

    def __init__(self, path: Path | None = None) -> None:
        if path is None:
            from hygeia.config import settings

            path = settings.vault_path()
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with contextlib.suppress(OSError):
            os.chmod(self.path.parent, 0o700)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        # vault.db was created 0644 (umask), leaving health data readable by
        # other users on the machine. Force 0600 after connect (the file only
        # exists after connect) plus the WAL/SHM files created by the PRAGMA.
        with contextlib.suppress(OSError):
            os.chmod(self.path, 0o600)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(SCHEMA)
            self._migrate_document_dates()
            self._conn.commit()
        self._secure_aux_files()

    def _migrate_document_dates(self) -> None:
        rows = self._conn.execute(
            "SELECT id, ts FROM documents WHERE length(ts) = 10"
        ).fetchall()
        for row in rows:
            self._conn.execute(
                "UPDATE documents SET ts = ? WHERE id = ?", (_iso(row["ts"]), row["id"])
            )

    def _secure_aux_files(self) -> None:
        """Apply 0600 to the .db and its WAL auxiliaries (-wal/-shm/-journal).

        SQLite creates those files under umask (typically 0644); because they
        carry vault pages, they inherit the same permission requirement.
        """
        for suffix in ("", "-wal", "-shm", "-journal"):
            with contextlib.suppress(OSError):
                target = Path(str(self.path) + suffix) if suffix else self.path
                if target.exists():
                    os.chmod(target, 0o600)

    # ── Observations ────────────────────────────────────────────────────────

    def add_observations(self, observations: Iterable[Observation]) -> int:
        """Insert observations, skipping exact duplicates. Returns rows added."""
        rows = [
            (
                obs.id,
                obs.metric,
                float(obs.value),
                obs.unit,
                _iso(obs.ts),
                obs.source,
                obs.device,
                json.dumps(obs.meta, ensure_ascii=False, default=str),
            )
            for obs in observations
            if obs.metric
        ]
        if not rows:
            return 0
        with self._lock:
            before = self._conn.total_changes
            self._conn.executemany(
                "INSERT OR IGNORE INTO observations "
                "(id, metric, value, unit, ts, source, device, meta) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
            self._conn.commit()
            return self._conn.total_changes - before

    def add_observation(self, observation: Observation) -> int:
        return self.add_observations([observation])

    def observations(
        self,
        metric: str | None = None,
        since: datetime | date | None = None,
        until: datetime | date | None = None,
        source: str | None = None,
        limit: int | None = None,
    ) -> list[Observation]:
        """Query observations in chronological order."""
        clauses: list[str] = []
        params: list[Any] = []
        if metric:
            clauses.append("metric = ?")
            params.append(metric)
        if since is not None:
            clauses.append("datetime(ts) >= datetime(?)")
            params.append(_iso(since))
        if until is not None:
            clauses.append("datetime(ts) <= datetime(?)")
            params.append(_iso(until))
        if source:
            clauses.append("source = ?")
            params.append(source)
        sql = "SELECT * FROM observations"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY datetime(ts) ASC"
        if limit:
            sql += " LIMIT ?"
            params.append(int(limit))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [self._observation(row) for row in rows]

    def recent(self, metric: str, days: int = 28) -> list[Observation]:
        """Observations for one metric over the last ``days`` days."""
        # datetime.now() is naive local while persisted ts values are UTC (see
        # records.canonical_ts) — around a DST/timezone boundary the window
        # shifted by hours. The whole vault uses UTC; SQLite compares text in Z.
        return self.observations(
            metric=metric, since=datetime.now(timezone.utc) - timedelta(days=days)
        )

    def latest(self, metric: str) -> Observation | None:
        """Most recent observation of a metric, or ``None``."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM observations WHERE metric = ? ORDER BY datetime(ts) DESC LIMIT 1",
                (metric,),
            ).fetchone()
        return self._observation(row) if row else None

    def metrics(self) -> dict[str, int]:
        """Every metric present, with how many observations each has."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT metric, COUNT(*) AS n FROM observations GROUP BY metric ORDER BY n DESC"
            ).fetchall()
        return {row["metric"]: row["n"] for row in rows}

    @staticmethod
    def _observation(row: sqlite3.Row) -> Observation:
        try:
            meta = json.loads(row["meta"])
        except (json.JSONDecodeError, TypeError):
            meta = {}
        return Observation(
            id=row["id"],
            metric=row["metric"],
            value=row["value"],
            unit=row["unit"],
            ts=parse_ts(row["ts"]),
            source=row["source"],
            device=row["device"],
            meta=meta,
        )

    # ── Documents ───────────────────────────────────────────────────────────

    def put(self, kind: str, record: Any) -> str:
        """Insert or replace a document record; returns its id."""
        data = to_dict(record)
        record_id = data.get("id") or ""
        ts_field = _TS_FIELD.get(kind, "ts")
        ts_value = getattr(record, ts_field, None)
        if ts_value is None:
            ts_value = data.get(ts_field)
        ts_text = _iso(ts_value) or datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO documents (id, kind, ts, data) VALUES (?, ?, ?, ?)",
                (record_id, kind, ts_text, json.dumps(data, ensure_ascii=False, default=str)),
            )
            self._conn.commit()
        return record_id

    def put_many(self, kind: str, records: Iterable[Any]) -> int:
        count = 0
        for record in records:
            self.put(kind, record)
            count += 1
        return count

    def documents(
        self,
        kind: str,
        since: datetime | date | None = None,
        until: datetime | date | None = None,
        limit: int | None = None,
    ) -> list[Any]:
        """Load documents of a kind, rebuilt into their dataclasses."""
        clauses = ["kind = ?"]
        params: list[Any] = [kind]
        if since is not None:
            clauses.append("datetime(ts) >= datetime(?)")
            params.append(_iso(since))
        if until is not None:
            clauses.append("datetime(ts) <= datetime(?)")
            params.append(_iso(until))
        sql = f"SELECT data FROM documents WHERE {' AND '.join(clauses)} ORDER BY datetime(ts) ASC"
        if limit:
            sql += " LIMIT ?"
            params.append(int(limit))
        rebuild = _REBUILD.get(kind)
        out: list[Any] = []
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        for row in rows:
            try:
                data = json.loads(row["data"])
                out.append(rebuild(data) if rebuild else data)
            except Exception as exc:
                logger.warning("could not rebuild %s document: %s", kind, exc)
        return out

    def get(self, kind: str, record_id: str) -> Any | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT data FROM documents WHERE kind = ? AND id = ?", (kind, record_id)
            ).fetchone()
        if row is None:
            return None
        data = json.loads(row["data"])
        rebuild = _REBUILD.get(kind)
        return rebuild(data) if rebuild else data

    def delete(self, kind: str, record_id: str) -> bool:
        with self._lock:
            cursor = self._conn.execute(
                "DELETE FROM documents WHERE kind = ? AND id = ?", (kind, record_id)
            )
            self._conn.commit()
        return cursor.rowcount > 0

    # ── Typed conveniences ──────────────────────────────────────────────────

    def add_meal(self, meal: Meal) -> str:
        return self.put("meal", meal)

    def meals(self, since=None, until=None, limit=None) -> list[Meal]:
        return self.documents("meal", since, until, limit)

    def add_lab_panel(self, panel: LabPanel) -> str:
        return self.put("lab", panel)

    def lab_panels(self, since=None, until=None, limit=None) -> list[LabPanel]:
        return self.documents("lab", since, until, limit)

    def add_sleep(self, session: SleepSession) -> str:
        return self.put("sleep", session)

    def sleep_sessions(self, since=None, until=None, limit=None) -> list[SleepSession]:
        return self.documents("sleep", since, until, limit)

    def add_workout(self, workout: Workout) -> str:
        return self.put("workout", workout)

    def workouts(self, since=None, until=None, limit=None) -> list[Workout]:
        return self.documents("workout", since, until, limit)

    def add_medication(self, medication: Medication) -> str:
        return self.put("medication", medication)

    def medications(self, active_only: bool = False) -> list[Medication]:
        meds: list[Medication] = self.documents("medication")
        return [m for m in meds if m.active()] if active_only else meds

    def add_dose(self, dose: DoseEvent) -> str:
        return self.put("dose", dose)

    def doses(self, since=None, until=None, limit=None) -> list[DoseEvent]:
        return self.documents("dose", since, until, limit)

    def add_symptom(self, symptom: Symptom) -> str:
        return self.put("symptom", symptom)

    def symptoms(self, since=None, until=None, limit=None) -> list[Symptom]:
        return self.documents("symptom", since, until, limit)

    def add_goal(self, goal: Goal) -> str:
        return self.put("goal", goal)

    def goals(self, active_only: bool = False) -> list[Goal]:
        goals: list[Goal] = self.documents("goal")
        return [g for g in goals if g.status == "active"] if active_only else goals

    def add_insight(self, insight: Insight) -> str:
        return self.put("insight", insight)

    def insights(self, since=None, until=None, limit=None) -> list[Insight]:
        return self.documents("insight", since, until, limit)

    # ── Housekeeping ────────────────────────────────────────────────────────

    def stats(self) -> dict[str, Any]:
        """Row counts and the observed date span — what ``hygeia info`` shows."""
        with self._lock:
            observations = self._conn.execute("SELECT COUNT(*) AS n FROM observations").fetchone()[
                "n"
            ]
            span = self._conn.execute(
                "SELECT MIN(datetime(ts)) AS lo, MAX(datetime(ts)) AS hi FROM observations"
            ).fetchone()
            kinds = {
                row["kind"]: row["n"]
                for row in self._conn.execute(
                    "SELECT kind, COUNT(*) AS n FROM documents GROUP BY kind"
                )
            }
            metric_count = len(self.metrics())
        return {
            "path": str(self.path),
            "observations": observations,
            "metrics": metric_count,
            "documents": kinds,
            "first": span["lo"] or "",
            "last": span["hi"] or "",
        }

    def close(self) -> None:
        with self._lock:
            self._conn.close()


_singleton: Vault | None = None
_singleton_lock = threading.Lock()


def get_vault() -> Vault:
    """Process-wide vault handle (opened lazily)."""
    global _singleton
    with _singleton_lock:
        if _singleton is None:
            _singleton = Vault()
        return _singleton


def reset_vault() -> None:
    """Drop the cached handle — used by tests and by ``--vault`` overrides."""
    global _singleton
    with _singleton_lock:
        if _singleton is not None:
            with contextlib.suppress(Exception):
                _singleton.close()
        _singleton = None
