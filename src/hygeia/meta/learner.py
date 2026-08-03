"""MetaLearner — which strategies actually work, recorded in SQLite.

Inherited from I.S.A.A.C.: every cognitive cycle records the mode it ran, the
strategy it used, whether it produced a usable result, and how long it took.
Over time this biases expert routing toward what has worked for *this* user's
data rather than what the keyword heuristic guessed.

Kept intentionally small. It records outcomes; it does not attempt to learn
anything clinical.
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS outcomes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ts         TEXT NOT NULL,
    task_kind  TEXT NOT NULL,
    strategy   TEXT NOT NULL,
    success    INTEGER NOT NULL,
    duration_s REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_outcome_task ON outcomes(task_kind, strategy);
"""


class MetaLearner:
    """Win-rates per (task kind, strategy)."""

    def __init__(self, path: Path | None = None) -> None:
        if path is None:
            from hygeia.config import settings

            path = settings.data_dir() / "meta.db"
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.path))
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    def record(
        self,
        task_kind: str,
        strategy: str,
        success: bool,
        duration_s: float = 0.0,
    ) -> None:
        self._conn.execute(
            "INSERT INTO outcomes (ts, task_kind, strategy, success, duration_s) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                datetime.now().isoformat(timespec="seconds"),
                task_kind,
                strategy,
                int(bool(success)),
                float(duration_s),
            ),
        )
        self._conn.commit()

    def win_rate(self, task_kind: str, strategy: str) -> float:
        row = self._conn.execute(
            "SELECT AVG(success) AS rate FROM outcomes WHERE task_kind = ? AND strategy = ?",
            (task_kind, strategy),
        ).fetchone()
        return float(row["rate"]) if row and row["rate"] is not None else 0.0

    def rank_strategies(self, task_kind: str, strategies: list[str]) -> list[str]:
        """Order strategies by observed win-rate, unknown ones last."""
        return sorted(strategies, key=lambda s: -self.win_rate(task_kind, s))

    def stats(self) -> dict[str, Any]:
        total = self._conn.execute("SELECT COUNT(*) AS n FROM outcomes").fetchone()["n"]
        by_task: dict[str, dict[str, dict[str, Any]]] = {}
        rows = self._conn.execute(
            "SELECT task_kind, strategy, COUNT(*) AS n, SUM(success) AS wins, "
            "AVG(duration_s) AS avg_s FROM outcomes GROUP BY task_kind, strategy"
        )
        for row in rows:
            by_task.setdefault(row["task_kind"], {})[row["strategy"]] = {
                "n": row["n"],
                "wins": row["wins"],
                "win_rate": (row["wins"] / row["n"]) if row["n"] else 0.0,
                "avg_seconds": round(row["avg_s"] or 0.0, 3),
            }
        return {"total": total, "by_task": by_task}

    def close(self) -> None:
        self._conn.close()


_singleton: MetaLearner | None = None


def get_meta_learner() -> MetaLearner:
    global _singleton
    if _singleton is None:
        _singleton = MetaLearner()
    return _singleton


def reset_meta_learner() -> None:
    """Drop the cached handle — used by tests."""
    global _singleton
    if _singleton is not None:
        _singleton.close()
    _singleton = None
