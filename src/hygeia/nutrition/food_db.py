"""A small offline food table.

Not a replacement for USDA FoodData Central — it is the offline fallback so
that logging "two eggs and oatmeal" produces real numbers with no network and
no API key. Values are per 100 g edible portion, from the USDA SR Legacy /
FNDDS reference values, rounded.

When an entry is missing, :func:`lookup` returns ``None`` and the caller either
asks the LLM or records the meal without macros — inventing a number for an
unknown food would quietly corrupt the intake series.
"""

from __future__ import annotations

from dataclasses import dataclass

from hygeia.core.records import FoodItem


@dataclass(frozen=True)
class FoodFacts:
    """Nutrition per 100 g."""

    name: str
    kcal: float
    protein_g: float
    carbs_g: float
    fat_g: float
    fiber_g: float = 0.0
    sugar_g: float = 0.0
    sodium_mg: float = 0.0
    typical_portion_g: float = 100.0
    aliases: tuple[str, ...] = ()


_FOODS: tuple[FoodFacts, ...] = (
    # Protein
    FoodFacts("chicken breast", 165, 31.0, 0.0, 3.6, 0, 0, 74, 120, ("chicken", "frango")),
    FoodFacts("beef mince", 250, 26.0, 0.0, 15.0, 0, 0, 75, 120, ("ground beef", "carne moída")),
    FoodFacts("steak", 271, 25.0, 0.0, 19.0, 0, 0, 60, 150, ("bife",)),
    FoodFacts("salmon", 208, 20.0, 0.0, 13.0, 0, 0, 59, 130, ("salmão",)),
    FoodFacts("tuna", 132, 28.0, 0.0, 1.3, 0, 0, 47, 100, ("atum",)),
    FoodFacts("egg", 143, 12.6, 0.7, 9.5, 0, 0.4, 142, 50, ("eggs", "ovo", "ovos")),
    FoodFacts("tofu", 76, 8.1, 1.9, 4.8, 0.3, 0.6, 7, 120, ()),
    FoodFacts("greek yogurt", 59, 10.0, 3.6, 0.4, 0, 3.2, 36, 170, ("yoghurt", "iogurte")),
    FoodFacts("whey protein", 375, 80.0, 7.5, 4.0, 0, 5.0, 300, 30, ("protein powder",)),
    FoodFacts("cottage cheese", 98, 11.1, 3.4, 4.3, 0, 2.7, 364, 150, ()),
    # Staples
    FoodFacts("rice", 130, 2.7, 28.0, 0.3, 0.4, 0.1, 1, 150, ("white rice", "arroz")),
    FoodFacts("brown rice", 123, 2.7, 25.6, 1.0, 1.6, 0.4, 4, 150, ("arroz integral",)),
    FoodFacts("pasta", 158, 5.8, 31.0, 0.9, 1.8, 0.6, 1, 180, ("spaghetti", "macarrão")),
    FoodFacts("bread", 265, 9.0, 49.0, 3.2, 2.7, 5.0, 491, 60, ("white bread", "pão")),
    FoodFacts("wholemeal bread", 247, 13.0, 41.0, 3.4, 7.0, 6.0, 450, 60, ("whole wheat bread",)),
    FoodFacts("oatmeal", 68, 2.4, 12.0, 1.4, 1.7, 0.3, 4, 240, ("oats", "porridge", "aveia")),
    FoodFacts("potato", 77, 2.0, 17.0, 0.1, 2.2, 0.8, 6, 200, ("batata",)),
    FoodFacts("sweet potato", 86, 1.6, 20.0, 0.1, 3.0, 4.2, 55, 200, ("batata doce",)),
    FoodFacts("black beans", 132, 8.9, 24.0, 0.5, 8.7, 0.3, 2, 150, ("feijão", "beans")),
    FoodFacts("lentils", 116, 9.0, 20.0, 0.4, 7.9, 1.8, 2, 150, ("lentilha",)),
    FoodFacts("quinoa", 120, 4.4, 21.3, 1.9, 2.8, 0.9, 7, 150, ()),
    # Vegetables & fruit
    FoodFacts("broccoli", 34, 2.8, 7.0, 0.4, 2.6, 1.7, 33, 100, ("brócolis",)),
    FoodFacts("spinach", 23, 2.9, 3.6, 0.4, 2.2, 0.4, 79, 80, ("espinafre",)),
    FoodFacts("salad greens", 15, 1.4, 2.9, 0.2, 1.3, 0.8, 28, 80, ("lettuce", "salada")),
    FoodFacts("tomato", 18, 0.9, 3.9, 0.2, 1.2, 2.6, 5, 120, ("tomate",)),
    FoodFacts("carrot", 41, 0.9, 10.0, 0.2, 2.8, 4.7, 69, 80, ("cenoura",)),
    FoodFacts("banana", 89, 1.1, 23.0, 0.3, 2.6, 12.0, 1, 120, ("bananas",)),
    FoodFacts("apple", 52, 0.3, 14.0, 0.2, 2.4, 10.0, 1, 180, ("maçã",)),
    FoodFacts("orange", 47, 0.9, 12.0, 0.1, 2.4, 9.0, 0, 150, ("laranja",)),
    FoodFacts("blueberries", 57, 0.7, 14.0, 0.3, 2.4, 10.0, 1, 100, ("berries",)),
    FoodFacts("avocado", 160, 2.0, 8.5, 15.0, 6.7, 0.7, 7, 100, ("abacate",)),
    # Fats, nuts, dairy
    FoodFacts("olive oil", 884, 0.0, 0.0, 100.0, 0, 0, 2, 14, ("azeite",)),
    FoodFacts("butter", 717, 0.9, 0.1, 81.0, 0, 0.1, 643, 10, ("manteiga",)),
    FoodFacts("almonds", 579, 21.0, 22.0, 50.0, 12.5, 4.4, 1, 30, ("amêndoas",)),
    FoodFacts("peanut butter", 588, 25.0, 20.0, 50.0, 6.0, 9.0, 429, 32, ("pasta de amendoim",)),
    FoodFacts("milk", 61, 3.2, 4.8, 3.3, 0, 5.1, 43, 240, ("leite",)),
    FoodFacts("cheese", 402, 25.0, 1.3, 33.0, 0, 0.5, 621, 30, ("cheddar", "queijo")),
    # Prepared & drinks
    FoodFacts("pizza", 266, 11.0, 33.0, 10.0, 2.3, 3.6, 598, 200, ()),
    FoodFacts("burger", 295, 17.0, 24.0, 14.0, 1.5, 5.0, 497, 220, ("hamburger",)),
    FoodFacts("fries", 312, 3.4, 41.0, 15.0, 3.8, 0.3, 210, 130, ("french fries", "batata frita")),
    FoodFacts("chocolate", 546, 4.9, 61.0, 31.0, 3.4, 48.0, 24, 40, ("chocolate bar",)),
    FoodFacts("coffee", 1, 0.1, 0.0, 0.0, 0, 0, 2, 240, ("café", "espresso")),
    FoodFacts("beer", 43, 0.5, 3.6, 0.0, 0, 0, 4, 330, ("cerveja",)),
    FoodFacts("orange juice", 45, 0.7, 10.4, 0.2, 0.2, 8.4, 1, 250, ("suco de laranja",)),
    FoodFacts("soda", 42, 0.0, 10.6, 0.0, 0, 10.6, 4, 330, ("coke", "refrigerante")),
)

_INDEX: dict[str, FoodFacts] = {}
for _food in _FOODS:
    _INDEX[_food.name] = _food
    for _alias in _food.aliases:
        _INDEX[_alias] = _food


def lookup(name: str) -> FoodFacts | None:
    """Find a food by name or alias; substring match as a fallback."""
    key = name.strip().casefold()
    if not key:
        return None
    if key in _INDEX:
        return _INDEX[key]
    # Longest containing entry wins, so "grilled chicken breast" beats "chicken".
    matches = [food for alias, food in _INDEX.items() if alias in key or key in alias]
    if not matches:
        return None
    return max(matches, key=lambda food: len(food.name))


def to_food_item(name: str, grams: float | None = None) -> FoodItem | None:
    """Build a :class:`FoodItem` for ``grams`` of a known food."""
    facts = lookup(name)
    if facts is None:
        return None
    weight = grams if grams is not None else facts.typical_portion_g
    scale = weight / 100.0
    return FoodItem(
        name=facts.name,
        quantity=1.0,
        unit=f"{weight:g} g",
        kcal=round(facts.kcal * scale, 1),
        protein_g=round(facts.protein_g * scale, 1),
        carbs_g=round(facts.carbs_g * scale, 1),
        fat_g=round(facts.fat_g * scale, 1),
        fiber_g=round(facts.fiber_g * scale, 1),
        sugar_g=round(facts.sugar_g * scale, 1),
        sodium_mg=round(facts.sodium_mg * scale, 1),
        confidence=0.7 if grams is None else 0.9,
    )


def search(query: str, limit: int = 10) -> list[FoodFacts]:
    """Substring search over the table."""
    key = query.strip().casefold()
    if not key:
        return []
    seen: dict[str, FoodFacts] = {}
    for alias, food in _INDEX.items():
        if key in alias:
            seen[food.name] = food
    return sorted(seen.values(), key=lambda food: food.name)[:limit]


def known_foods() -> list[str]:
    return sorted(food.name for food in _FOODS)
