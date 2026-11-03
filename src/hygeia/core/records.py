"""Shared health records — the single source of truth.

Every module (ingest, vault, analysis, coach, shopping, experts, mcp) imports
these from here; nothing else may redefine them.  Plain dataclasses keep
serialisation trivial and avoid heavyweight dependencies in the core.

Timestamps are :class:`~datetime.datetime` objects in memory and ISO-8601
strings on disk — :func:`to_dict` handles the conversion, so no module has to
remember which side of the boundary it is on.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone, tzinfo
from typing import Any, Literal


def new_id(prefix: str = "id") -> str:
    """Short unique identifier, e.g. ``obs_3f9a2c1b``."""
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def _localise_naive(value: datetime) -> datetime:
    """Attach the machine's local timezone to a naive datetime."""
    if value.tzinfo is not None:
        return value
    local_tz = datetime.now().astimezone().tzinfo or timezone.utc
    return value.replace(tzinfo=local_tz)


def canonical_ts(value: datetime) -> datetime:
    """Return a timezone-aware UTC timestamp with second precision."""
    return _localise_naive(value).astimezone(timezone.utc).replace(microsecond=0)


def utc_now() -> datetime:
    """Current time in the one timezone used by persisted records."""
    return datetime.now(timezone.utc).replace(microsecond=0)


def _jsonify(value: Any) -> Any:
    if isinstance(value, datetime):
        return canonical_ts(value).isoformat(timespec="seconds").replace("+00:00", "Z")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _jsonify(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonify(v) for v in value]
    return value


def to_dict(record: Any) -> dict[str, Any]:
    """Serialise any record dataclass to a JSON-safe dict."""
    return _jsonify(asdict(record))


def try_parse_ts(value: Any) -> datetime | None:
    """Parse a timestamp strictly, returning ``None`` for invalid input.

    Wearable exports are inconsistent — Apple writes
    ``2026-03-01 07:14:02 -0300``, Google writes epoch nanoseconds, CSVs write
    whatever the spreadsheet felt like. Every importer funnels through here.
    """
    if isinstance(value, datetime):
        return canonical_ts(value)
    if isinstance(value, date):
        return canonical_ts(datetime(value.year, value.month, value.day))
    if isinstance(value, (int, float)):
        # Heuristic on magnitude: seconds, milliseconds, or nanoseconds.
        number = float(value)
        if number != number or number in {float("inf"), float("-inf")}:
            return None
        if number > 1e17:
            number /= 1e9
        elif number > 1e11:
            number /= 1e3
        try:
            return datetime.fromtimestamp(number, tz=timezone.utc)
        except (OSError, OverflowError, ValueError):
            return None
    text = str(value).strip()
    if not text:
        return None
    # Apple Health's " +0000" offset needs the colon ISO wants; Zulu likewise.
    candidate = text.replace("Z", "+00:00")
    if len(candidate) > 5 and candidate[-5] in "+-" and candidate[-3] != ":":
        candidate = f"{candidate[:-2]}:{candidate[-2:]}"
    for fmt in (None, "%Y-%m-%d %H:%M:%S %z", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            if fmt is None:
                return canonical_ts(datetime.fromisoformat(candidate))
            return canonical_ts(datetime.strptime(text, fmt))
        except ValueError:
            continue
    return None


def parse_ts(value: Any) -> datetime:
    """Parse a timestamp, with a compatibility fallback for interactive APIs.

    Importers and persistence code must use :func:`try_parse_ts`; silently
    assigning an invalid health record to the current time corrupts history.
    This wrapper remains for older callers that require a concrete datetime.
    """
    return try_parse_ts(value) or utc_now()


def parse_date(value: Any) -> date | None:
    """Parse a date-only value without shifting it across timezones.

    ``parse_ts`` converts to UTC, which moves a local midnight to the previous
    calendar day east of Greenwich. Calendar facts (a collection date, a
    medication start) must survive that conversion.
    """
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        pass
    for fmt in ("%d/%m/%Y", "%Y/%m/%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    parsed = try_parse_ts(value)
    return parsed.date() if parsed else None


def local_ts(value: datetime, tz: tzinfo | None = None) -> datetime:
    """Render a stored timestamp in ``tz`` (default: local)."""
    return canonical_ts(value).astimezone(tz)


def local_date(value: datetime, tz: tzinfo | None = None) -> date:
    """Calendar date for a stored timestamp, in ``tz`` (default: local)."""
    return canonical_ts(value).astimezone(tz).date()


# ---------------------------------------------------------------------------
# Measurements
# ---------------------------------------------------------------------------


@dataclass
class Observation:
    """One measurement of one canonical metric at one instant.

    This is the atom of the whole system: a step count, a glucose reading, a
    weight, a self-reported mood score. Richer structures (sleep, meals, labs)
    also *emit* Observations so that trend and anomaly code has a single shape
    to work with.
    """

    id: str = field(default_factory=lambda: new_id("obs"))
    metric: str = ""
    """Canonical name from :mod:`hygeia.core.metrics`."""
    value: float = 0.0
    unit: str = ""
    ts: datetime = field(default_factory=utc_now)
    source: str = "manual"
    """Origin: 'apple_health' | 'google_fit' | 'fhir' | 'cgm' | 'csv' | 'manual' | 'vision'."""
    device: str = ""
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class SleepSession:
    """One night, as reported by a wearable or entered by hand."""

    id: str = field(default_factory=lambda: new_id("slp"))
    start: datetime = field(default_factory=utc_now)
    end: datetime = field(default_factory=utc_now)
    duration_h: float = 0.0
    efficiency: float | None = None
    """Asleep ÷ time in bed, as a percentage."""
    deep_h: float | None = None
    rem_h: float | None = None
    light_h: float | None = None
    awake_h: float | None = None
    resting_hr: float | None = None
    hrv: float | None = None
    source: str = "manual"


@dataclass
class Workout:
    """A single training session."""

    id: str = field(default_factory=lambda: new_id("wkt"))
    kind: str = ""
    """'run' | 'ride' | 'swim' | 'strength' | 'walk' | free text."""
    start: datetime = field(default_factory=utc_now)
    duration_min: float = 0.0
    distance_km: float | None = None
    energy_kcal: float | None = None
    avg_hr: float | None = None
    max_hr: float | None = None
    perceived_effort: int | None = None
    """RPE 1–10, if recorded."""
    source: str = "manual"


# ---------------------------------------------------------------------------
# Nutrition
# ---------------------------------------------------------------------------


@dataclass
class FoodItem:
    """One component of a meal, with whatever nutrition is known."""

    name: str = ""
    quantity: float = 1.0
    unit: str = "serving"
    kcal: float = 0.0
    protein_g: float = 0.0
    carbs_g: float = 0.0
    fat_g: float = 0.0
    fiber_g: float = 0.0
    sugar_g: float = 0.0
    sodium_mg: float = 0.0
    micros: dict[str, float] = field(default_factory=dict)
    """Micronutrients in their conventional units, e.g. {'iron_mg': 2.1}."""
    confidence: float = 1.0
    """Below 1.0 when estimated (e.g. from a photo) rather than looked up."""


@dataclass
class Meal:
    """A logged eating occasion."""

    id: str = field(default_factory=lambda: new_id("meal"))
    ts: datetime = field(default_factory=utc_now)
    kind: Literal["breakfast", "lunch", "dinner", "snack", "drink"] = "snack"
    items: list[FoodItem] = field(default_factory=list)
    notes: str = ""
    photo_path: str = ""
    source: str = "manual"

    def totals(self) -> dict[str, float]:
        """Sum the macros across every item, scaled by quantity."""
        keys = ("kcal", "protein_g", "carbs_g", "fat_g", "fiber_g", "sugar_g", "sodium_mg")
        out = dict.fromkeys(keys, 0.0)
        for item in self.items:
            for key in keys:
                out[key] += getattr(item, key) * item.quantity
        return out


# ---------------------------------------------------------------------------
# Clinical
# ---------------------------------------------------------------------------


@dataclass
class LabResult:
    """One analyte from a lab panel, with the lab's own reference interval."""

    analyte: str = ""
    value: float = 0.0
    unit: str = ""
    ref_low: float | None = None
    ref_high: float | None = None
    flag: Literal["low", "normal", "high", "critical", "unknown"] = "unknown"
    note: str = ""

    def evaluate(self) -> str:
        """Recompute :attr:`flag` from the reference interval; returns it."""
        if self.ref_low is None and self.ref_high is None:
            self.flag = "unknown"
        elif self.ref_low is not None and self.value < self.ref_low:
            self.flag = "low"
        elif self.ref_high is not None and self.value > self.ref_high:
            self.flag = "high"
        else:
            self.flag = "normal"
        return self.flag


@dataclass
class LabPanel:
    """A set of results drawn at one time — a blood panel, a urinalysis."""

    id: str = field(default_factory=lambda: new_id("lab"))
    collected: date = field(default_factory=date.today)
    panel_name: str = ""
    results: list[LabResult] = field(default_factory=list)
    lab_name: str = ""
    ordering_provider: str = ""
    source: str = "manual"
    notes: str = ""

    def abnormal(self) -> list[LabResult]:
        """Results outside their reference interval."""
        return [r for r in self.results if r.flag in {"low", "high", "critical"}]

    def get(self, analyte: str) -> LabResult | None:
        target = analyte.casefold()
        for result in self.results:
            if result.analyte.casefold() == target:
                return result
        return None


@dataclass
class Medication:
    """A medication or supplement the user is taking."""

    id: str = field(default_factory=lambda: new_id("med"))
    name: str = ""
    dose: float = 0.0
    unit: str = "mg"
    schedule: list[str] = field(default_factory=list)
    """Times of day in 24h form, e.g. ['08:00', '20:00']."""
    purpose: str = ""
    prescription: bool = False
    started: date | None = None
    stopped: date | None = None
    quantity_on_hand: float | None = None
    """Units (tablets, capsules, mL) remaining — drives refill forecasting."""
    units_per_dose: float = 1.0
    notes: str = ""

    def active(self, on: date | None = None) -> bool:
        day = on or date.today()
        if self.started and day < self.started:
            return False
        return not (self.stopped and day > self.stopped)

    def daily_units(self) -> float:
        """Units consumed per day at the prescribed schedule."""
        return self.units_per_dose * max(len(self.schedule), 0)


@dataclass
class DoseEvent:
    """A single taken/skipped dose — the raw material for adherence."""

    id: str = field(default_factory=lambda: new_id("dose"))
    medication_id: str = ""
    ts: datetime = field(default_factory=utc_now)
    taken: bool = True
    scheduled_for: str = ""
    """The schedule slot this event belongs to, e.g. '08:00'."""
    note: str = ""


@dataclass
class Symptom:
    """A self-reported symptom — the input to triage and correlation."""

    id: str = field(default_factory=lambda: new_id("sym"))
    ts: datetime = field(default_factory=utc_now)
    name: str = ""
    severity: int = 0
    """0–10 self-rating."""
    duration_min: float | None = None
    notes: str = ""


# ---------------------------------------------------------------------------
# Agent output
# ---------------------------------------------------------------------------


@dataclass
class Insight:
    """Something HYGEIA noticed in the data, with the evidence for it.

    ``severity`` is an *attention* level, never a diagnosis: 'urgent' means
    "stop reading and contact a clinician", not "you have condition X".
    """

    id: str = field(default_factory=lambda: new_id("ins"))
    ts: datetime = field(default_factory=utc_now)
    title: str = ""
    detail: str = ""
    metric: str = ""
    severity: Literal["info", "watch", "act", "urgent"] = "info"
    evidence: list[str] = field(default_factory=list)
    """Plain statements of the numbers behind the claim."""
    confidence: float = 0.5
    tags: list[str] = field(default_factory=list)


@dataclass
class Goal:
    """A target the user is working toward, measured against real data."""

    id: str = field(default_factory=lambda: new_id("goal"))
    metric: str = ""
    target: float = 0.0
    direction: Literal["increase", "decrease", "maintain"] = "maintain"
    by: date | None = None
    baseline: float | None = None
    created: date = field(default_factory=date.today)
    status: Literal["active", "met", "missed", "paused"] = "active"
    note: str = ""

    def progress(self, current: float) -> float:
        """Fraction of the way from baseline to target, clamped to 0..1."""
        if self.baseline is None or self.baseline == self.target:
            return 1.0 if current == self.target else 0.0
        fraction = (current - self.baseline) / (self.target - self.baseline)
        return max(0.0, min(1.0, fraction))


@dataclass
class Recommendation:
    """A suggested change, tagged with how good the evidence behind it is."""

    id: str = field(default_factory=lambda: new_id("rec"))
    title: str = ""
    rationale: str = ""
    actions: list[str] = field(default_factory=list)
    category: str = "general"
    """'sleep' | 'nutrition' | 'activity' | 'medical' | 'environment' | 'general'."""
    evidence_level: Literal["strong", "moderate", "limited", "self-data", "expert-opinion"] = (
        "self-data"
    )
    effort: Literal["low", "medium", "high"] = "low"
    expected_effect: str = ""


@dataclass
class ShoppingItem:
    """One thing HYGEIA thinks the user needs, and why."""

    id: str = field(default_factory=lambda: new_id("buy"))
    name: str = ""
    category: str = "general"
    """'medication' | 'supplement' | 'grocery' | 'equipment' | 'device' | 'general'."""
    reason: str = ""
    quantity: int = 1
    unit: str = "unit"
    est_price: float = 0.0
    currency: str = "USD"
    urgency: Literal["now", "this_week", "this_month", "whenever"] = "whenever"
    search_query: str = ""
    """What to type into a store's search box — HYGEIA does not link out."""
    evidence: list[str] = field(default_factory=list)
    requires_prescription: bool = False
    clinician_first: bool = False
    """Set when a lab result or symptom motivated the item.

    Buying a supplement to correct an abnormal lab result without knowing *why*
    it is abnormal can mask the cause — iron is the textbook example. Items
    marked here are listed as "discuss first", not "add to cart".
    """


@dataclass
class Basket:
    """A proposed purchase list, pending human approval.

    ``approved`` starts ``False`` and only a person may set it. Nothing in this
    package places an order; the basket is a shopping list you take with you.
    """

    id: str = field(default_factory=lambda: new_id("cart"))
    created: datetime = field(default_factory=utc_now)
    items: list[ShoppingItem] = field(default_factory=list)
    budget: float = 0.0
    currency: str = "USD"
    approved: bool = False
    note: str = ""

    def total(self) -> float:
        return round(sum(item.est_price * item.quantity for item in self.items), 2)

    def over_budget(self) -> bool:
        return self.budget > 0 and self.total() > self.budget


@dataclass
class TriageResult:
    """Output of the red-flag screen — always computed before anything else."""

    level: Literal["emergency", "urgent", "routine", "self-care", "none"] = "none"
    message: str = ""
    matched: list[str] = field(default_factory=list)
    """The specific red-flag patterns that fired."""
    advice: str = ""

    def blocking(self) -> bool:
        """True when the answer must lead with escalation, not analysis."""
        return self.level in {"emergency", "urgent"}


@dataclass
class Briefing:
    """A daily or weekly summary — the agent's main recurring product."""

    id: str = field(default_factory=lambda: new_id("brief"))
    period: Literal["day", "week"] = "day"
    on: date = field(default_factory=date.today)
    headline: str = ""
    insights: list[Insight] = field(default_factory=list)
    recommendations: list[Recommendation] = field(default_factory=list)
    metrics: dict[str, float] = field(default_factory=dict)
    markdown: str = ""
