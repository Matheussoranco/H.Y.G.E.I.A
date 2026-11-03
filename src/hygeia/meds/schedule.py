"""Medication scheduling: what is due, what was missed, when it runs out.

Adherence is computed from recorded :class:`~hygeia.core.records.DoseEvent`
rows against each medication's schedule. A missing record is treated as a
missed dose only for days the medication was actually active — otherwise
adding a medication today would report months of retroactive non-adherence.

Nothing here advises a dose. It counts what the user told it and forecasts when
the box will be empty; that is a logistics problem, not a clinical one.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from hygeia.core.records import DoseEvent, Medication, local_date


@dataclass
class Adherence:
    """How reliably one medication was taken over a window."""

    medication_id: str = ""
    name: str = ""
    window_days: int = 30
    expected: int = 0
    taken: int = 0
    missed: int = 0
    rate: float = 0.0
    current_streak: int = 0
    """Consecutive recent days with every scheduled dose taken."""
    summary: str = ""

    def good(self) -> bool:
        return self.rate >= 0.8


@dataclass
class Refill:
    """When a medication runs out, and whether to reorder now."""

    medication_id: str = ""
    name: str = ""
    units_left: float = 0.0
    units_per_day: float = 0.0
    days_left: float | None = None
    runs_out: date | None = None
    reorder_now: bool = False
    summary: str = ""


@dataclass
class DueDose:
    """A scheduled dose for today that has no matching record yet."""

    medication_id: str = ""
    name: str = ""
    at: str = ""
    overdue: bool = False


REORDER_LEAD_DAYS = 10
"""Reorder when this many days of supply remain — covers pharmacy turnaround."""


def _active_days(medication: Medication, since: date, until: date) -> int:
    """Days in the window during which the medication was actually active."""
    if until < since:
        return 0
    start = max(since, medication.started or since)
    end = min(until, medication.stopped or until)
    if end < start:
        return 0
    return (end - start).days + 1


def adherence(
    medication: Medication,
    doses: list[DoseEvent],
    days: int = 30,
    today: date | None = None,
) -> Adherence:
    """Compute adherence for one medication over the last ``days`` days."""
    today = today or date.today()
    since = today - timedelta(days=days - 1)
    per_day = max(len(medication.schedule), 1)
    active = _active_days(medication, since, today)

    report = Adherence(
        medication_id=medication.id,
        name=medication.name,
        window_days=days,
        expected=active * per_day,
    )
    if report.expected == 0:
        report.summary = f"{medication.name}: not active in the last {days} days."
        return report

    relevant = [
        d
        for d in doses
        if d.medication_id == medication.id and since <= local_date(d.ts) <= today
    ]
    report.taken = sum(1 for d in relevant if d.taken)
    report.missed = max(report.expected - report.taken, 0)
    report.rate = min(report.taken / report.expected, 1.0)

    by_day: dict[date, int] = {}
    for dose in relevant:
        if dose.taken:
            day_taken = local_date(dose.ts)
            by_day[day_taken] = by_day.get(day_taken, 0) + 1
    day = today
    while day >= since and by_day.get(day, 0) >= per_day:
        report.current_streak += 1
        day -= timedelta(days=1)

    report.summary = (
        f"{medication.name}: {report.taken}/{report.expected} doses taken "
        f"({report.rate:.0%}) over {days} days"
    )
    if report.current_streak:
        report.summary += f", {report.current_streak}-day streak"
    return report


def refill(medication: Medication, today: date | None = None) -> Refill:
    """Forecast when a medication runs out from the recorded stock."""
    today = today or date.today()
    per_day = medication.daily_units()
    report = Refill(
        medication_id=medication.id,
        name=medication.name,
        units_left=medication.quantity_on_hand or 0.0,
        units_per_day=per_day,
    )

    if medication.quantity_on_hand is None:
        report.summary = f"{medication.name}: quantity on hand not recorded."
        return report
    if per_day <= 0:
        report.summary = f"{medication.name}: no schedule set, so usage cannot be forecast."
        return report

    report.days_left = medication.quantity_on_hand / per_day
    report.runs_out = today + timedelta(days=int(report.days_left))
    report.reorder_now = report.days_left <= REORDER_LEAD_DAYS
    report.summary = (
        f"{medication.name}: {medication.quantity_on_hand:g} unit(s) left, "
        f"about {report.days_left:.0f} day(s) — runs out {report.runs_out.isoformat()}"
    )
    if report.reorder_now:
        report.summary += " · reorder now"
    return report


def due_today(
    medications: list[Medication],
    doses: list[DoseEvent],
    now: datetime | None = None,
) -> list[DueDose]:
    """Scheduled doses for today with no recorded event yet."""
    now = now or datetime.now()
    today = local_date(now)
    recorded: dict[tuple[str, str], bool] = {
        (d.medication_id, d.scheduled_for): True for d in doses if local_date(d.ts) == today
    }

    out: list[DueDose] = []
    for medication in medications:
        if not medication.active(today):
            continue
        for slot in medication.schedule:
            if (medication.id, slot) in recorded:
                continue
            out.append(
                DueDose(
                    medication_id=medication.id,
                    name=medication.name,
                    at=slot,
                    overdue=_slot_time(slot) < now.time(),
                )
            )
    out.sort(key=lambda d: d.at)
    return out


def _slot_time(slot: str) -> time:
    try:
        hour, minute = slot.split(":")
        return time(int(hour), int(minute))
    except (ValueError, AttributeError):
        return time(23, 59)


def review(vault: Any = None, days: int = 30) -> dict[str, Any]:
    """Adherence, refills and today's outstanding doses across all medications."""
    if vault is None:
        from hygeia.vault.store import get_vault

        vault = get_vault()

    medications = vault.medications(active_only=True)
    doses = vault.doses(since=datetime.now() - timedelta(days=days + 1))
    return {
        "adherence": [adherence(m, doses, days) for m in medications],
        "refills": [refill(m) for m in medications],
        "due_today": due_today(medications, doses),
        "medications": len(medications),
    }
