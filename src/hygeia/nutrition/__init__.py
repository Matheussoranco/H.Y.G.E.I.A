"""Nutrition package: energy/nutrient targets and an offline food table."""

from hygeia.nutrition.food_db import FoodFacts, known_foods, lookup, search, to_food_item
from hygeia.nutrition.targets import Gap, Targets, compare, daily_targets, resting_metabolic_rate

__all__ = [
    "FoodFacts",
    "Gap",
    "Targets",
    "compare",
    "daily_targets",
    "known_foods",
    "lookup",
    "resting_metabolic_rate",
    "search",
    "to_food_item",
]
