"""Tools over the health vault: log, read, trend, compare, correlate."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from hygeia.core.metrics import METRICS, format_value, label_for
from hygeia.core.records import Symptom, local_ts, to_dict
from hygeia.tools.registry import ToolRegistry, schema


def log_metric(metric: str, value: float, unit: str = "", when: str = "") -> Any:
    """Record one measurement."""
    from hygeia.core.records import try_parse_ts
    from hygeia.ingest.normalize import normalize
    from hygeia.vault.store import get_vault

    if when and try_parse_ts(when) is None:
        return {"ok": False, "error": f"invalid timestamp '{when}'"}
    observation = normalize(metric, value, unit, when or datetime.now(), source="manual")
    if observation is None:
        return {
            "ok": False,
            "error": f"invalid metric, value, unit or timestamp for '{metric}'",
            "known": sorted(METRICS)[:30],
        }
    added = get_vault().add_observation(observation)
    return {
        "ok": True,
        "metric": observation.metric,
        "value": observation.value,
        "unit": observation.unit,
        "at": observation.ts.isoformat(timespec="seconds"),
        "added": added,
    }


def log_symptom(name: str, severity: int = 5, notes: str = "") -> Any:
    """Record a symptom, screening it for red flags at the same time."""
    from hygeia.safety.triage import triage, triage_markdown
    from hygeia.vault.store import get_vault

    symptom = Symptom(name=name, severity=int(severity), notes=notes)
    get_vault().add_symptom(symptom)

    screen = triage(f"{name} {notes}")
    return {
        "ok": True,
        "id": symptom.id,
        "triage_level": screen.level,
        "message": triage_markdown(screen) or "no red flags matched",
    }


def latest(metric: str) -> Any:
    """Most recent value of a metric."""
    from hygeia.vault.store import get_vault

    observation = get_vault().latest(metric)
    if observation is None:
        return {"ok": False, "error": f"no data for '{metric}'"}
    return {
        "ok": True,
        "metric": observation.metric,
        "value": observation.value,
        "unit": observation.unit,
        "formatted": format_value(observation.metric, observation.value),
        "at": observation.ts.isoformat(timespec="seconds"),
        "source": observation.source,
    }


def metric_trend(metric: str, days: int = 28) -> Any:
    """Trend for one metric over a window."""
    from hygeia.analysis.trends import trend
    from hygeia.vault.store import get_vault

    vault = get_vault()
    observations = vault.observations(metric=metric, since=datetime.now() - timedelta(days=days))
    if not observations:
        return {"ok": False, "error": f"no data for '{metric}' in the last {days} days"}
    result = trend(observations, metric, window_days=days)
    return {
        "ok": True,
        "metric": result.metric,
        "direction": result.direction,
        "baseline": round(result.baseline, 3),
        "recent": round(result.recent, 3),
        "change_pct": round(result.change_pct, 1),
        "days_of_data": result.n_days,
        "better": result.better,
        "summary": result.summary,
        "evidence": result.evidence,
    }


def day_summary(on: str = "") -> Any:
    """Everything recorded on one day."""
    from hygeia.core.records import parse_date
    from hygeia.vault.timeline import Timeline

    if on:
        parsed = parse_date(on)
        if parsed is None:
            return {"ok": False, "error": f"invalid date '{on}'"}
        target = parsed
    else:
        target = date.today()
    timeline = Timeline()
    events = timeline.day(target)
    totals = timeline.daily_totals(target)
    return {
        "ok": True,
        "date": target.isoformat(),
        "metrics": {label_for(m): format_value(m, v) for m, v in totals.items()},
        "events": [
            {"at": local_ts(e.ts).strftime("%H:%M"), "kind": e.kind, "summary": e.summary}
            for e in events
        ],
    }


def check_ranges() -> Any:
    """Compare every metric's latest value to its reference range."""
    from hygeia.analysis.anomaly import check_reference

    breaches = check_reference()
    return {
        "ok": True,
        "out_of_range": [
            {"metric": b.metric, "value": b.value, "status": b.status, "message": b.message}
            for b in breaches
        ],
        "count": len(breaches),
    }


def find_correlations(metric: str, days: int = 90, max_lag: int = 1) -> Any:
    """Look for metrics associated with a target metric."""
    from hygeia.analysis.correlate import scan

    found = scan(metric, days=days, max_lag=max_lag)
    return {
        "ok": True,
        "target": found["target"],
        "comparisons": found["comparisons"],
        "note": found.get("note", ""),
        "results": [
            {
                "with": c.metric_b,
                "r": round(c.r, 3),
                "n": c.n,
                "lag_days": c.lag_days,
                "summary": c.summary,
                "caveat": c.caveat(),
            }
            for c in found.get("results", [])[:10]
        ],
    }


def import_export(path: str) -> Any:
    """Import a health export file into the vault."""
    from hygeia.ingest import ingest_file

    return ingest_file(path)


def list_metrics() -> Any:
    """Which metrics have data, and how much."""
    from hygeia.vault.store import get_vault

    vault = get_vault()
    counts = vault.metrics()
    return {
        "ok": True,
        "metrics": [{"metric": m, "label": label_for(m), "readings": n} for m, n in counts.items()],
        "stats": vault.stats(),
    }


def read_lab(path: str) -> Any:
    """Read a lab report (PDF/image/text) and store it."""
    from hygeia.vault.store import get_vault
    from hygeia.vision.lab_report import read_lab_report

    panel = read_lab_report(path)
    if panel.results:
        get_vault().add_lab_panel(panel)
    return to_dict(panel)


def log_meal(description: str, when: str = "") -> Any:
    """Log a meal from a text description."""
    from hygeia.core.records import try_parse_ts
    from hygeia.vault.store import get_vault
    from hygeia.vision.meal import parse_meal_text

    parsed_when = try_parse_ts(when) if when else None
    if when and parsed_when is None:
        return {"ok": False, "error": f"invalid timestamp '{when}'"}
    meal = parse_meal_text(description, parsed_when)
    get_vault().add_meal(meal)
    return {"ok": True, "id": meal.id, "kind": meal.kind, "totals": meal.totals()}


def register_tools(registry: ToolRegistry) -> None:
    """Register the health tools into a registry."""
    registry.tool(
        "log_metric",
        "Record one measurement (e.g. weight 72.5 kg, systolic_bp 118 mmHg).",
        schema(
            {
                "metric": {"type": "string"},
                "value": {"type": "number"},
                "unit": {"type": "string"},
                "when": {"type": "string", "description": "ISO timestamp; defaults to now."},
            },
            ["metric", "value"],
        ),
        risk=3,
    )(log_metric)

    registry.tool(
        "log_symptom",
        "Record a symptom and run the red-flag triage screen over it.",
        schema(
            {
                "name": {"type": "string"},
                "severity": {"type": "integer", "description": "0-10"},
                "notes": {"type": "string"},
            },
            ["name"],
        ),
        risk=3,
    )(log_symptom)

    registry.tool(
        "log_meal",
        "Log a meal from a text description; macros come from the offline food table.",
        schema({"description": {"type": "string"}, "when": {"type": "string"}}, ["description"]),
        risk=3,
    )(log_meal)

    registry.tool(
        "latest_value",
        "Most recent value of a metric.",
        schema({"metric": {"type": "string"}}, ["metric"]),
    )(latest)

    registry.tool(
        "metric_trend",
        "Trend for one metric: baseline vs recent, slope, and whether it is material.",
        schema({"metric": {"type": "string"}, "days": {"type": "integer"}}, ["metric"]),
    )(metric_trend)

    registry.tool(
        "day_summary",
        "Everything recorded on one day: aggregated metrics plus the event log.",
        schema({"on": {"type": "string", "description": "ISO date; defaults to today."}}),
    )(day_summary)

    registry.tool(
        "check_ranges",
        "Compare every metric's latest value against published reference ranges.",
        schema({}),
    )(check_ranges)

    registry.tool(
        "find_correlations",
        "Search for metrics associated with a target metric, over lags of 0..max_lag days.",
        schema(
            {
                "metric": {"type": "string"},
                "days": {"type": "integer"},
                "max_lag": {"type": "integer"},
            },
            ["metric"],
        ),
    )(find_correlations)

    registry.tool(
        "import_export",
        "Import a health export (Apple Health, Google Fit, FHIR, CGM, CSV) into the vault.",
        schema({"path": {"type": "string"}}, ["path"]),
        risk=3,
    )(import_export)

    registry.tool(
        "read_lab",
        "Read a lab report from a PDF, image or text file and store the panel.",
        schema({"path": {"type": "string"}}, ["path"]),
        risk=3,
    )(read_lab)

    registry.tool(
        "list_metrics",
        "Which metrics have data in the vault, and how many readings each has.",
        schema({}),
    )(list_metrics)
