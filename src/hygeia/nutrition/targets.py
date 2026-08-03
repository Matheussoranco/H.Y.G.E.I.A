"""Energy and nutrient targets derived from the user's profile.

Uses Mifflin–St Jeor for resting metabolic rate — the equation that validation
studies consistently find least biased in adults — scaled by an activity
factor. Everything here is an *estimate for a population average of your size*;
individual metabolic rates vary by roughly ±10% around these numbers, which is
why the coach compares measured intake against measured weight change rather
than trusting the target.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Activity multipliers applied to RMR (Harris–Benedict convention).
ACTIVITY_FACTORS = {
    "sedentary": 1.2,
    "light": 1.375,
    "moderate": 1.55,
    "active": 1.725,
    "athlete": 1.9,
}

# Reference daily intakes for adults. Values follow the US DRI / EFSA adult
# recommendations; they are population guidance, not personal prescriptions.
MICRONUTRIENT_RDA: dict[str, tuple[float, str]] = {
    "vitamin_d_ug": (20.0, "µg"),
    "vitamin_c_mg": (85.0, "mg"),
    "vitamin_b12_ug": (2.4, "µg"),
    "folate_ug": (400.0, "µg"),
    "iron_mg": (12.0, "mg"),
    "calcium_mg": (1000.0, "mg"),
    "magnesium_mg": (380.0, "mg"),
    "zinc_mg": (10.0, "mg"),
    "potassium_mg": (3500.0, "mg"),
    "omega3_mg": (500.0, "mg"),
}

SODIUM_LIMIT_MG = 2300.0
"""Upper guidance, not a target — most intakes exceed it."""

FIBER_PER_1000_KCAL = 14.0
"""Dietary Guidelines convention, so fibre scales with intake."""


@dataclass
class Targets:
    """Daily nutrition targets for one person."""

    rmr_kcal: float = 0.0
    tdee_kcal: float = 0.0
    energy_kcal: float = 0.0
    """Adjusted for the user's weight goal."""
    protein_g: float = 0.0
    carbs_g: float = 0.0
    fat_g: float = 0.0
    fiber_g: float = 0.0
    sodium_max_mg: float = SODIUM_LIMIT_MG
    water_l: float = 0.0
    micros: dict[str, float] = field(default_factory=dict)
    basis: list[str] = field(default_factory=list)
    """Plain statements of how each number was derived."""


def resting_metabolic_rate(
    weight_kg: float,
    height_cm: float,
    age: int,
    sex: str = "unspecified",
) -> float:
    """Mifflin–St Jeor RMR in kcal/day.

    For an unspecified sex the two constants are averaged rather than defaulting
    to male, which would overstate the estimate by ~78 kcal/day.
    """
    base = 10.0 * weight_kg + 6.25 * height_cm - 5.0 * age
    if sex == "male":
        return base + 5.0
    if sex == "female":
        return base - 161.0
    return base - 78.0


def daily_targets(
    weight_kg: float | None = None,
    height_cm: float | None = None,
    age: int | None = None,
    sex: str | None = None,
    activity: str | None = None,
    goal: str = "maintain",
) -> Targets:
    """Compute daily targets, filling gaps from the configured profile.

    ``goal`` is ``'lose'``, ``'maintain'`` or ``'gain'``. The deficit and
    surplus are deliberately modest (±15%): larger swings cost lean mass on the
    way down and add fat on the way up.
    """
    from hygeia.config import settings

    profile = settings.profile
    weight_kg = weight_kg or profile.weight_kg or 70.0
    height_cm = height_cm or profile.height_cm or 170.0
    age = age or profile.age or 35
    sex = sex or profile.sex
    activity = activity or profile.activity_level

    rmr = resting_metabolic_rate(weight_kg, height_cm, age, sex)
    factor = ACTIVITY_FACTORS.get(activity, 1.55)
    tdee = rmr * factor

    adjustment = {"lose": 0.85, "gain": 1.15}.get(goal, 1.0)
    energy = tdee * adjustment

    # Protein per kg bodyweight: enough to protect lean mass, more when in a
    # deficit or training hard.
    protein_per_kg = 1.6
    if goal == "lose":
        protein_per_kg = 2.0
    elif activity in {"active", "athlete"}:
        protein_per_kg = 1.8
    protein_g = protein_per_kg * weight_kg

    fat_g = 0.8 * weight_kg
    remaining = energy - (protein_g * 4.0) - (fat_g * 9.0)
    carbs_g = max(remaining / 4.0, 0.0)

    return Targets(
        rmr_kcal=round(rmr),
        tdee_kcal=round(tdee),
        energy_kcal=round(energy),
        protein_g=round(protein_g),
        carbs_g=round(carbs_g),
        fat_g=round(fat_g),
        fiber_g=round(FIBER_PER_1000_KCAL * energy / 1000.0),
        sodium_max_mg=SODIUM_LIMIT_MG,
        water_l=round(0.033 * weight_kg, 1),
        micros={name: value for name, (value, _) in MICRONUTRIENT_RDA.items()},
        basis=[
            f"Mifflin–St Jeor RMR {rmr:.0f} kcal for {weight_kg:.0f} kg, "
            f"{height_cm:.0f} cm, age {age}, sex {sex}",
            f"activity factor {factor} ({activity}) → TDEE {tdee:.0f} kcal",
            f"goal '{goal}' → {energy:.0f} kcal/day",
            f"protein {protein_per_kg:g} g/kg bodyweight",
        ],
    )


@dataclass
class Gap:
    """The distance between a target and what was actually eaten."""

    nutrient: str
    target: float
    actual: float
    unit: str = "g"
    ratio: float = 0.0

    def short(self) -> bool:
        return self.ratio < 0.8

    def over(self) -> bool:
        return self.ratio > 1.2

    def describe(self) -> str:
        pct = self.ratio * 100.0
        verb = "short of" if self.short() else ("over" if self.over() else "close to")
        return (
            f"{self.nutrient}: {self.actual:.0f}{self.unit} vs "
            f"{self.target:.0f}{self.unit} target ({pct:.0f}%) — {verb} target"
        )


def compare(intake: dict[str, float], targets: Targets) -> list[Gap]:
    """Compare an actual day's intake against the targets.

    ``intake`` keys follow :class:`~hygeia.core.records.Meal.totals`.
    Sodium is inverted: exceeding the limit is the problem, not falling short.
    """
    pairs = (
        ("energy", "kcal", intake.get("kcal", 0.0), targets.energy_kcal, "kcal"),
        ("protein", "protein_g", intake.get("protein_g", 0.0), targets.protein_g, "g"),
        ("carbohydrate", "carbs_g", intake.get("carbs_g", 0.0), targets.carbs_g, "g"),
        ("fat", "fat_g", intake.get("fat_g", 0.0), targets.fat_g, "g"),
        ("fibre", "fiber_g", intake.get("fiber_g", 0.0), targets.fiber_g, "g"),
    )
    gaps = [
        Gap(
            nutrient=name,
            target=target,
            actual=actual,
            unit=unit,
            ratio=(actual / target) if target else 0.0,
        )
        for name, _key, actual, target, unit in pairs
    ]
    sodium = intake.get("sodium_mg", 0.0)
    gaps.append(
        Gap(
            nutrient="sodium",
            target=targets.sodium_max_mg,
            actual=sodium,
            unit="mg",
            ratio=(sodium / targets.sodium_max_mg) if targets.sodium_max_mg else 0.0,
        )
    )
    return gaps
