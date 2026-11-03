"""Meals from text and from photographs.

``"2 eggs, 80g oatmeal and a banana"`` resolves entirely offline against the
food table. A photograph needs a vision model, and the estimate it produces is
marked with a low confidence — portion size from a single 2D image is genuinely
uncertain, and pretending otherwise would corrupt the intake series that the
coach later reasons over.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from hygeia.core.records import FoodItem, Meal, local_ts
from hygeia.llm.prompts import VISION_SYSTEM
from hygeia.llm.structured import coerce_float, extract_json_list
from hygeia.nutrition.food_db import lookup, to_food_item
from hygeia.vision.ocr import describe_image

logger = logging.getLogger(__name__)

# "150 g chicken", "2 eggs", "a banana", "1 cup rice"
_PORTION = re.compile(
    r"(?:(?P<count>\d+(?:[.,]\d+)?)\s*(?P<unit>g|gram|grams|kg|ml|l|oz|cup|cups|slice|slices|"
    r"piece|pieces|serving|servings)?\s+)?(?P<name>[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ ]{1,40})",
    re.IGNORECASE,
)

_UNIT_GRAMS = {
    "g": 1.0,
    "gram": 1.0,
    "grams": 1.0,
    "kg": 1000.0,
    "ml": 1.0,  # water-equivalent; good enough for drinks
    "l": 1000.0,
    "oz": 28.35,
    "cup": 240.0,
    "cups": 240.0,
}

MEAL_KIND_BY_HOUR = ((5, "breakfast"), (11, "lunch"), (16, "snack"), (19, "dinner"))


def infer_kind(when: datetime | None = None) -> str:
    """Guess the meal kind from the clock."""
    hour = local_ts(when).hour if when is not None else datetime.now().hour
    kind = "snack"
    for start, name in MEAL_KIND_BY_HOUR:
        if hour >= start:
            kind = name
    return kind


def parse_meal_text(description: str, when: datetime | None = None) -> Meal:
    """Resolve a written meal against the offline food table.

    Items the table does not know are still recorded — with zeroed macros and
    ``confidence=0.0`` — so the meal log stays honest about what it could not
    quantify instead of dropping the food entirely.
    """
    when = when or datetime.now()
    meal = Meal(ts=when, kind=infer_kind(when), notes=description, source="text")

    for chunk in re.split(r"[,;\n]|\band\b|\be\b", description):
        chunk = chunk.strip()
        if not chunk:
            continue
        match = _PORTION.search(chunk)
        if match is None:
            continue

        name = match.group("name").strip()
        facts = lookup(name)
        count = coerce_float(match.group("count"), 1.0) if match.group("count") else 1.0
        unit = (match.group("unit") or "").lower()

        if facts is None:
            meal.items.append(
                FoodItem(name=name, quantity=count, unit=unit or "serving", confidence=0.0)
            )
            continue

        if unit in _UNIT_GRAMS:
            grams = count * _UNIT_GRAMS[unit]
            item = to_food_item(facts.name, grams)
        else:
            # A bare count means portions: "2 eggs" → 2 × typical portion.
            item = to_food_item(facts.name, facts.typical_portion_g * count)
        if item is not None:
            meal.items.append(item)

    return meal


def _items_from_json(entries: list[Any]) -> list[FoodItem]:
    items: list[FoodItem] = []
    for entry in entries:
        if not isinstance(entry, dict) or not entry.get("name"):
            continue
        name = str(entry["name"])
        grams = coerce_float(entry.get("grams"), 0.0)

        # Prefer the food table's numbers over the model's when it knows the
        # food: a looked-up value is a measurement, an estimated one is a guess.
        if grams and lookup(name) is not None:
            item = to_food_item(name, grams)
            if item is not None:
                item.confidence = 0.5
                items.append(item)
                continue

        items.append(
            FoodItem(
                name=name,
                quantity=1.0,
                unit=f"{grams:g} g" if grams else "serving",
                kcal=coerce_float(entry.get("kcal")),
                protein_g=coerce_float(entry.get("protein_g")),
                carbs_g=coerce_float(entry.get("carbs_g")),
                fat_g=coerce_float(entry.get("fat_g")),
                fiber_g=coerce_float(entry.get("fiber_g")),
                sodium_mg=coerce_float(entry.get("sodium_mg")),
                confidence=0.4,
            )
        )
    return items


_PHOTO_PROMPT = (
    "List every food and drink visible in this photograph as a JSON array. Each "
    'element: {"name": str, "grams": number, "kcal": number, "protein_g": number, '
    '"carbs_g": number, "fat_g": number, "fiber_g": number, "sodium_mg": number}. '
    "Estimate the portion in grams from visual cues (plate size, utensils). If you "
    "cannot identify a food, name it as best you can and set the numbers to 0."
)


def read_meal_photo(
    path: str | Path,
    client: Any = None,
    when: datetime | None = None,
) -> Meal:
    """Estimate a meal from a photograph.

    Returns an empty meal (with a note explaining why) when no vision backend
    is available or the privacy gate is closed.
    """
    when = when or datetime.now()
    target = Path(path)
    meal = Meal(
        ts=when,
        kind=infer_kind(when),
        photo_path=str(target),
        source="vision",
    )

    raw = describe_image(target, _PHOTO_PROMPT, system=VISION_SYSTEM, client=client)
    if not raw:
        meal.notes = (
            "No estimate: photo analysis needs a vision model and "
            "HYGEIA_PRIVACY__ALLOW_IMAGE_EGRESS=true."
        )
        return meal

    meal.items = _items_from_json(extract_json_list(raw))
    if not meal.items:
        meal.notes = "The model returned no recognisable foods for this photo."
    else:
        meal.notes = "Portions estimated from a photograph — treat the numbers as approximate."
    return meal


def estimate_meal(
    description: str = "",
    photo: str | Path | None = None,
    client: Any = None,
    when: datetime | None = None,
) -> Meal:
    """Build a meal from text, a photo, or both (text wins where they overlap)."""
    if photo is not None:
        meal = read_meal_photo(photo, client=client, when=when)
        if description:
            text_meal = parse_meal_text(description, when)
            known = {item.name.casefold() for item in meal.items}
            meal.items += [i for i in text_meal.items if i.name.casefold() not in known]
            meal.notes = (meal.notes + " " + description).strip()
        return meal
    return parse_meal_text(description, when)


def meal_markdown(meal: Meal) -> str:
    """Render a meal and its totals."""
    totals = meal.totals()
    lines = [f"**{meal.kind.capitalize()}** — {local_ts(meal.ts).strftime('%Y-%m-%d %H:%M')}", ""]
    if not meal.items:
        lines.append("_No items recorded._")
    else:
        for item in meal.items:
            uncertain = " _(estimated)_" if item.confidence < 0.6 else ""
            lines.append(
                f"- {item.name} ({item.unit}) — {item.kcal * item.quantity:.0f} kcal, "
                f"{item.protein_g * item.quantity:.0f} g protein{uncertain}"
            )
        lines += [
            "",
            f"**Total:** {totals['kcal']:.0f} kcal · {totals['protein_g']:.0f} g protein · "
            f"{totals['carbs_g']:.0f} g carbs · {totals['fat_g']:.0f} g fat · "
            f"{totals['fiber_g']:.0f} g fibre",
        ]
    if meal.notes:
        lines += ["", f"_{meal.notes}_"]
    return "\n".join(lines)
