"""A small product catalogue for pricing and phrasing shopping suggestions.

Prices are rough retail figures used to keep a basket inside a budget, not
quotes — HYGEIA has no store integration and deliberately does not link out to
one. Each entry carries the search phrase a person would actually type, which
is more useful (and more durable) than an affiliate link.

Note which entries are marked ``clinician_first``. Correcting a lab value by
buying a supplement can hide the reason it was abnormal; iron is the textbook
case, where supplementing without a documented deficiency is actively harmful.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Product:
    """A generic thing that can be bought, with a typical price."""

    key: str
    name: str
    category: str
    est_price: float
    unit: str = "unit"
    search_query: str = ""
    clinician_first: bool = False
    note: str = ""


CATALOG: dict[str, Product] = {
    product.key: product
    for product in (
        # ── Food-first sources for common shortfalls ────────────────────────
        Product(
            "protein_food",
            "High-protein staples (eggs, yoghurt, legumes)",
            "grocery",
            18.0,
            "week",
            "greek yogurt eggs lentils",
        ),
        Product(
            "fiber_food",
            "High-fibre staples (beans, oats, berries)",
            "grocery",
            15.0,
            "week",
            "black beans rolled oats frozen berries",
        ),
        Product(
            "omega3_food",
            "Oily fish (salmon, sardines)",
            "grocery",
            20.0,
            "week",
            "salmon fillet sardines",
        ),
        Product(
            "leafy_greens",
            "Leafy greens and vegetables",
            "grocery",
            12.0,
            "week",
            "spinach broccoli mixed vegetables",
        ),
        Product(
            "potassium_food",
            "Potassium-rich foods (beans, potato, banana)",
            "grocery",
            10.0,
            "week",
            "bananas potatoes white beans",
        ),
        # ── Supplements ─────────────────────────────────────────────────────
        Product(
            "vitamin_d",
            "Vitamin D3 supplement",
            "supplement",
            12.0,
            "bottle",
            "vitamin d3 1000 iu",
            True,
            "the right amount depends on your measured level — confirm before starting",
        ),
        Product(
            "vitamin_b12",
            "Vitamin B12 supplement",
            "supplement",
            11.0,
            "bottle",
            "vitamin b12 methylcobalamin",
            True,
            "low B12 has causes worth identifying, not just correcting",
        ),
        Product(
            "iron",
            "Iron supplement",
            "supplement",
            10.0,
            "bottle",
            "ferrous sulfate iron supplement",
            True,
            "iron should not be taken without a documented deficiency — excess iron is harmful",
        ),
        Product(
            "omega3",
            "Omega-3 (EPA/DHA) capsules",
            "supplement",
            20.0,
            "bottle",
            "omega 3 fish oil epa dha",
        ),
        Product(
            "creatine",
            "Creatine monohydrate",
            "supplement",
            22.0,
            "tub",
            "creatine monohydrate micronized",
        ),
        Product(
            "whey",
            "Whey protein powder",
            "supplement",
            35.0,
            "tub",
            "whey protein isolate unflavoured",
        ),
        Product(
            "magnesium", "Magnesium supplement", "supplement", 14.0, "bottle", "magnesium glycinate"
        ),
        Product(
            "electrolytes",
            "Electrolyte sachets",
            "supplement",
            16.0,
            "box",
            "electrolyte powder sachets no sugar",
        ),
        # ── Consumables ─────────────────────────────────────────────────────
        Product(
            "cgm_sensor",
            "CGM sensor",
            "medical-supply",
            75.0,
            "sensor",
            "continuous glucose monitor sensor",
            True,
            "the sensor model must match your reader",
        ),
        Product(
            "glucose_strips",
            "Blood glucose test strips",
            "medical-supply",
            25.0,
            "box",
            "blood glucose test strips",
        ),
        Product("lancets", "Lancets", "medical-supply", 8.0, "box", "lancets 30g"),
        Product(
            "bp_cuff_batteries",
            "Batteries for blood-pressure monitor",
            "general",
            6.0,
            "pack",
            "aa batteries",
        ),
        # ── Equipment ───────────────────────────────────────────────────────
        Product(
            "running_shoes",
            "Running shoes",
            "equipment",
            120.0,
            "pair",
            "running shoes neutral cushioned",
        ),
        Product(
            "resistance_bands",
            "Resistance band set",
            "equipment",
            25.0,
            "set",
            "resistance bands set with handles",
        ),
        Product(
            "dumbbells", "Adjustable dumbbells", "equipment", 150.0, "pair", "adjustable dumbbells"
        ),
        Product("yoga_mat", "Exercise mat", "equipment", 30.0, "unit", "exercise mat 6mm"),
        Product("foam_roller", "Foam roller", "equipment", 25.0, "unit", "foam roller"),
        Product(
            "water_bottle",
            "Reusable water bottle",
            "equipment",
            20.0,
            "unit",
            "insulated water bottle 1l",
        ),
        Product(
            "blackout_curtains",
            "Blackout curtains",
            "equipment",
            45.0,
            "pair",
            "blackout curtains bedroom",
        ),
        Product(
            "sleep_mask",
            "Sleep mask and earplugs",
            "equipment",
            15.0,
            "set",
            "contoured sleep mask earplugs",
        ),
        # ── Devices ─────────────────────────────────────────────────────────
        Product(
            "bp_monitor",
            "Home blood-pressure monitor",
            "device",
            60.0,
            "unit",
            "upper arm blood pressure monitor validated",
        ),
        Product(
            "smart_scale",
            "Body-composition scale",
            "device",
            55.0,
            "unit",
            "smart scale body composition",
        ),
        Product(
            "pulse_oximeter", "Pulse oximeter", "device", 30.0, "unit", "fingertip pulse oximeter"
        ),
        Product(
            "food_scale", "Kitchen scale", "device", 20.0, "unit", "digital kitchen scale grams"
        ),
    )
}


def get(key: str) -> Product | None:
    """Look up a product by key."""
    return CATALOG.get(key)


def price(key: str, default: float = 0.0) -> float:
    """Typical price for a product key."""
    product = CATALOG.get(key)
    return product.est_price if product else default


def in_category(category: str) -> list[Product]:
    """Every product in a category, by name."""
    return sorted((p for p in CATALOG.values() if p.category == category), key=lambda p: p.name)


def categories() -> list[str]:
    return sorted({p.category for p in CATALOG.values()})
