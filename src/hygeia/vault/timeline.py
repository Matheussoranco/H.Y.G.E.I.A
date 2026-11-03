"""The unified timeline — every record type on one chronological axis.

Health data arrives in silos: the watch owns sleep, the phone owns steps, the
lab owns bloodwork, the user owns how they felt. Answering "why was Tuesday
bad?" means putting all of it on one line and reading across. That is the only
job of this module.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

from hygeia.core.metrics import CUMULATIVE_METRICS, format_value, label_for
from hygeia.core.records import (
    DoseEvent,
    LabPanel,
    Meal,
    Observation,
    SleepSession,
    Symptom,
    Workout,
    local_ts,
    parse_ts,
)

EVENT_KINDS = ("sleep", "workout", "meal", "symptom", "dose", "lab", "observation")


@dataclass
class Event:
    """One thing that happened, rendered for reading rather than computing."""

    ts: datetime
    kind: str
    summary: str
    detail: dict[str, Any] = field(default_factory=dict)


def _day_bounds(on: date) -> tuple[datetime, datetime]:
    start = datetime.combine(on, time.min)
    return start, start + timedelta(days=1)


class Timeline:
    """Chronological view across every record type in the vault."""

    def __init__(self, vault: Any = None) -> None:
        if vault is None:
            from hygeia.vault.store import get_vault

            vault = get_vault()
        self.vault = vault

    # ── Building ────────────────────────────────────────────────────────────

    def events(
        self,
        since: datetime | date | None = None,
        until: datetime | date | None = None,
        kinds: Iterable[str] | None = None,
        include_observations: bool = False,
    ) -> list[Event]:
        """Merge records into one time-ordered list.

        Raw observations are excluded by default: a day of watch data is
        thousands of heart-rate points, which would bury the handful of events
        a human actually wants to read.
        """
        wanted = set(kinds) if kinds else set(EVENT_KINDS)
        if not include_observations:
            wanted.discard("observation")

        out: list[Event] = []
        if "sleep" in wanted:
            out += [self._sleep_event(s) for s in self.vault.sleep_sessions(since, until)]
        if "workout" in wanted:
            out += [self._workout_event(w) for w in self.vault.workouts(since, until)]
        if "meal" in wanted:
            out += [self._meal_event(m) for m in self.vault.meals(since, until)]
        if "symptom" in wanted:
            out += [self._symptom_event(s) for s in self.vault.symptoms(since, until)]
        if "dose" in wanted:
            out += [self._dose_event(d) for d in self.vault.doses(since, until)]
        if "lab" in wanted:
            out += [self._lab_event(p) for p in self.vault.lab_panels(since, until)]
        if "observation" in wanted:
            raw = self.vault.observations(since=since, until=until)
            out += [self._observation_event(o) for o in raw]

        out.sort(key=lambda event: event.ts)
        return out

    def day(self, on: date | None = None, include_observations: bool = False) -> list[Event]:
        """Everything recorded on one calendar day."""
        start, end = _day_bounds(on or date.today())
        return self.events(start, end, include_observations=include_observations)

    # ── Aggregation ─────────────────────────────────────────────────────────

    def daily_totals(self, on: date | None = None) -> dict[str, float]:
        """Per-metric daily figures, aggregated the way each metric wants.

        Counts sum (steps, calories), states average (heart rate, weight).
        Summing a day of heart-rate samples produces a meaningless number, so
        the distinction is carried explicitly rather than assumed.
        """
        start, end = _day_bounds(on or date.today())
        observations = self.vault.observations(since=start, until=end)
        return summarise(observations)

    def markdown(self, events: list[Event] | None = None, on: date | None = None) -> str:
        """Render a day (or a supplied event list) as a readable log."""
        if events is None:
            events = self.day(on)
        heading = f"## {(on or date.today()).isoformat()}"
        if not events:
            return f"{heading}\n\n_Nothing recorded._"
        lines = [heading, ""]
        for event in events:
            lines.append(
                f"- `{local_ts(event.ts).strftime('%H:%M')}` **{event.kind}** — {event.summary}"
            )
        return "\n".join(lines)

    # ── Event builders ──────────────────────────────────────────────────────

    @staticmethod
    def _sleep_event(session: SleepSession) -> Event:
        parts = [f"{session.duration_h:.1f} h"]
        if session.efficiency is not None:
            parts.append(f"{session.efficiency:.0f}% efficiency")
        if session.deep_h is not None:
            parts.append(f"{session.deep_h:.1f} h deep")
        return Event(
            ts=session.start,
            kind="sleep",
            summary=", ".join(parts),
            detail={"id": session.id, "source": session.source},
        )

    @staticmethod
    def _workout_event(workout: Workout) -> Event:
        parts = [workout.kind or "workout", f"{workout.duration_min:.0f} min"]
        if workout.distance_km:
            parts.append(f"{workout.distance_km:.2f} km")
        if workout.avg_hr:
            parts.append(f"avg {workout.avg_hr:.0f} bpm")
        return Event(
            ts=workout.start,
            kind="workout",
            summary=" · ".join(parts),
            detail={"id": workout.id},
        )

    @staticmethod
    def _meal_event(meal: Meal) -> Event:
        totals = meal.totals()
        names = ", ".join(item.name for item in meal.items[:4]) or "(unlisted)"
        return Event(
            ts=meal.ts,
            kind="meal",
            summary=f"{meal.kind}: {names} — {totals['kcal']:.0f} kcal, "
            f"{totals['protein_g']:.0f} g protein",
            detail={"id": meal.id, **totals},
        )

    @staticmethod
    def _symptom_event(symptom: Symptom) -> Event:
        return Event(
            ts=symptom.ts,
            kind="symptom",
            summary=f"{symptom.name} (severity {symptom.severity}/10)",
            detail={"id": symptom.id, "notes": symptom.notes},
        )

    @staticmethod
    def _dose_event(dose: DoseEvent) -> Event:
        state = "taken" if dose.taken else "missed"
        return Event(
            ts=dose.ts,
            kind="dose",
            summary=f"{dose.medication_id} {state}"
            + (f" (scheduled {dose.scheduled_for})" if dose.scheduled_for else ""),
            detail={"id": dose.id, "taken": dose.taken},
        )

    @staticmethod
    def _lab_event(panel: LabPanel) -> Event:
        abnormal = panel.abnormal()
        summary = f"{panel.panel_name or 'lab panel'} — {len(panel.results)} results"
        if abnormal:
            names = ", ".join(r.analyte for r in abnormal[:3])
            summary += f", {len(abnormal)} outside range ({names})"
        return Event(
            ts=parse_ts(datetime.combine(panel.collected, time(9, 0))),
            kind="lab",
            summary=summary,
            detail={"id": panel.id},
        )

    @staticmethod
    def _observation_event(obs: Observation) -> Event:
        return Event(
            ts=obs.ts,
            kind="observation",
            summary=f"{label_for(obs.metric)}: {format_value(obs.metric, obs.value)}",
            detail={"metric": obs.metric, "value": obs.value, "source": obs.source},
        )


def summarise(observations: Iterable[Observation]) -> dict[str, float]:
    """Aggregate observations per metric: sum for counts, mean for states."""
    buckets: dict[str, list[float]] = {}
    for obs in observations:
        buckets.setdefault(obs.metric, []).append(obs.value)
    out: dict[str, float] = {}
    for metric, values in buckets.items():
        if not values:
            continue
        out[metric] = sum(values) if metric in CUMULATIVE_METRICS else sum(values) / len(values)
    return out
