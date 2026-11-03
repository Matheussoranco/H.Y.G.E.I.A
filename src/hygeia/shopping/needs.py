"""Derive what the user actually needs to buy, from what the data shows.

The rule this module follows: **every item must trace to a measurement.** No
generic wellness upsell, no "people like you also bought". If nothing in the
data justifies a purchase, the honest output is an empty list — and
:func:`derive` returns one regularly, which is the point.

Ordering of preference is food first, then equipment, and supplements last and
only where a measurement supports them. Anything motivated by a lab result is
marked ``clinician_first`` rather than dropped into a basket.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from hygeia.core.records import ShoppingItem, local_date
from hygeia.shopping.catalog import CATALOG, Product

logger = logging.getLogger(__name__)

# Lab analytes that map to a purchasable, with the direction that matters.
_LAB_TRIGGERS: dict[str, tuple[str, str]] = {
    "vitamin d (25-oh)": ("low", "vitamin_d"),
    "vitamin b12": ("low", "vitamin_b12"),
    "ferritin": ("low", "iron"),
    "haemoglobin": ("low", "iron"),
    "hemoglobin": ("low", "iron"),
}

RUNNING_SHOE_KM = 600.0
"""Cumulative distance after which running shoes are typically worn out."""


def _item_from(
    product: Product,
    reason: str,
    evidence: list[str],
    urgency: str = "whenever",
    quantity: int = 1,
) -> ShoppingItem:
    from hygeia.config import settings

    return ShoppingItem(
        name=product.name,
        category=product.category,
        reason=reason,
        quantity=quantity,
        unit=product.unit,
        est_price=product.est_price,
        currency=settings.shopping.currency,
        urgency=urgency,  # type: ignore[arg-type]
        search_query=product.search_query,
        evidence=evidence,
        clinician_first=product.clinician_first,
    )


# ---------------------------------------------------------------------------
# Individual need detectors
# ---------------------------------------------------------------------------


def medication_needs(vault: Any) -> list[ShoppingItem]:
    """Refills for medications that are running low."""
    from hygeia.config import settings
    from hygeia.meds.schedule import review

    out: list[ShoppingItem] = []
    for forecast in review(vault).get("refills", []):
        if not forecast.reorder_now or forecast.days_left is None:
            continue
        medication = next(
            (m for m in vault.medications(active_only=True) if m.id == forecast.medication_id),
            None,
        )
        urgency = "now" if forecast.days_left <= 3 else "this_week"
        out.append(
            ShoppingItem(
                name=f"{forecast.name} refill",
                category="medication",
                reason=f"about {forecast.days_left:.0f} day(s) of supply left",
                quantity=1,
                unit="pack",
                est_price=0.0,
                currency=settings.shopping.currency,
                urgency=urgency,  # type: ignore[arg-type]
                search_query=forecast.name,
                evidence=[forecast.summary],
                requires_prescription=bool(medication and medication.prescription),
            )
        )
    return out


def nutrition_needs(vault: Any, days: int = 14) -> list[ShoppingItem]:
    """Food suggestions for nutrients that are consistently short.

    Requires at least a week of logged meals: recommending groceries off two
    logged days would be reacting to a sampling artefact, not a diet.
    """
    from hygeia.nutrition.targets import compare, daily_targets

    since = datetime.now() - timedelta(days=days)
    meals = vault.meals(since=since)
    if not meals:
        return []

    logged_days = {local_date(meal.ts) for meal in meals}
    if len(logged_days) < 7:
        return []

    totals: dict[str, float] = {}
    for meal in meals:
        for key, value in meal.totals().items():
            totals[key] = totals.get(key, 0.0) + value
    daily = {key: value / len(logged_days) for key, value in totals.items()}

    targets = daily_targets()
    out: list[ShoppingItem] = []
    for gap in compare(daily, targets):
        if not gap.short():
            continue
        product_key = {
            "protein": "protein_food",
            "fibre": "fiber_food",
        }.get(gap.nutrient)
        if product_key is None:
            continue
        out.append(
            _item_from(
                CATALOG[product_key],
                f"{gap.nutrient} averaged {gap.ratio:.0%} of target over "
                f"{len(logged_days)} logged days",
                [gap.describe(), f"based on {len(meals)} meals across {len(logged_days)} days"],
                urgency="this_week",
            )
        )
    return out


def lab_needs(vault: Any, days: int = 365) -> list[ShoppingItem]:
    """Items suggested by an abnormal lab result — always clinician-first."""
    since = datetime.now() - timedelta(days=days)
    panels = vault.lab_panels(since=since)
    if not panels:
        return []

    latest = panels[-1]
    out: list[ShoppingItem] = []
    for result in latest.abnormal():
        trigger = _LAB_TRIGGERS.get(result.analyte.casefold())
        if trigger is None:
            continue
        direction, product_key = trigger
        if result.flag != direction:
            continue
        product = CATALOG[product_key]
        item = _item_from(
            product,
            f"{result.analyte} came back {result.flag} "
            f"({result.value:g} {result.unit}) on {latest.collected.isoformat()}",
            [
                f"{result.analyte} {result.value:g} {result.unit}, reference "
                f"{result.ref_low if result.ref_low is not None else '—'}"
                f"–{result.ref_high if result.ref_high is not None else '—'}"
            ],
            urgency="this_month",
        )
        item.clinician_first = True
        if product.note:
            item.reason += f" — {product.note}"
        out.append(item)
    return out


def consumable_needs(vault: Any, days: int = 30) -> list[ShoppingItem]:
    """Sensors and strips for devices the data shows are in active use."""
    since = datetime.now() - timedelta(days=days)
    cgm_readings = [
        o for o in vault.observations(metric="glucose", since=since) if o.source == "cgm"
    ]
    out: list[ShoppingItem] = []
    if len(cgm_readings) > 200:
        last = max(o.ts for o in cgm_readings)
        out.append(
            _item_from(
                CATALOG["cgm_sensor"],
                "your CGM is in continuous use, so sensors are a recurring need",
                [
                    f"{len(cgm_readings)} CGM readings in the last {days} days",
                    f"most recent {local_date(last).isoformat()}",
                ],
                urgency="this_month",
            )
        )
    return out


def equipment_needs(vault: Any) -> list[ShoppingItem]:
    """Gear implied by training volume or an active goal."""
    out: list[ShoppingItem] = []

    since = datetime.now() - timedelta(days=180)
    distance = sum(o.value for o in vault.observations(metric="distance", since=since))
    if distance >= RUNNING_SHOE_KM:
        out.append(
            _item_from(
                CATALOG["running_shoes"],
                f"you have covered about {distance:.0f} km in six months — "
                f"midsole foam is usually spent by {RUNNING_SHOE_KM:.0f} km",
                [f"{distance:.0f} km of recorded distance since {since.date().isoformat()}"],
                urgency="this_month",
            )
        )

    for goal in vault.goals(active_only=True):
        if goal.metric == "sleep_duration" and goal.direction == "increase":
            out.append(
                _item_from(
                    CATALOG["blackout_curtains"],
                    "you have an active goal to sleep longer, and light is the "
                    "single biggest controllable disruptor",
                    [f"active goal: {goal.metric} → {goal.target:g}"],
                    urgency="whenever",
                )
            )
        if goal.metric in {"systolic_bp", "diastolic_bp"} and not vault.observations(
            metric=goal.metric, since=datetime.now() - timedelta(days=30)
        ):
            out.append(
                _item_from(
                    CATALOG["bp_monitor"],
                    "you have a blood-pressure goal but no readings this month — "
                    "the goal cannot be tracked without a cuff",
                    [f"active goal: {goal.metric} → {goal.target:g}"],
                    urgency="this_week",
                )
            )
    return out


# ---------------------------------------------------------------------------
# Aggregate
# ---------------------------------------------------------------------------

_URGENCY_ORDER = {"now": 0, "this_week": 1, "this_month": 2, "whenever": 3}


def derive(vault: Any = None) -> list[ShoppingItem]:
    """Everything the data currently justifies buying, most urgent first."""
    if vault is None:
        from hygeia.vault.store import get_vault

        vault = get_vault()

    items: list[ShoppingItem] = []
    for detector in (
        medication_needs,
        nutrition_needs,
        lab_needs,
        consumable_needs,
        equipment_needs,
    ):
        try:
            items += detector(vault)
        except Exception as exc:
            # One failing detector must not cost the user the whole list.
            logger.warning("need detector %s failed: %s", detector.__name__, exc)

    seen: set[str] = set()
    unique: list[ShoppingItem] = []
    for item in items:
        key = item.name.casefold()
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)

    unique.sort(key=lambda i: _URGENCY_ORDER.get(i.urgency, 3))
    return unique
