"""Sleep, activity and nutrition experts — the modifiable side of health."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from hygeia.core.records import local_date
from hygeia.experts.base import Expert, ExpertAnswer, keyword_score, metric_report
from hygeia.safety.constitution import enforce as _enforce_scope


class SleepExpert(Expert):
    """Sleep duration, efficiency and stage composition."""

    name = "sleep"
    description = "Sleep duration, efficiency, deep/REM composition"
    metrics = ("sleep_duration", "sleep_efficiency", "deep_sleep", "rem_sleep")

    KEYWORDS = [
        "sleep",
        "slept",
        "sleeping",
        "insomnia",
        "rested",
        "tired",
        "bed",
        "bedtime",
        "rem",
        "deep sleep",
        "nap",
        "dormir",
        "sono",
    ]

    def score(self, question: str) -> float:
        return keyword_score(question, self.KEYWORDS, per_hit=0.3)

    def answer(
        self,
        question: str,
        client: Any = None,
        vault: Any = None,
    ) -> ExpertAnswer:
        store = self._vault(vault)
        prose, evidence, confidence = metric_report("sleep_duration", store)
        if confidence == 0.0:
            return ExpertAnswer(
                expert=self.name,
                answer=(
                    "There is no sleep data in your vault. Import an Apple Health or "
                    "Health Connect export to populate it."
                ),
                confidence=0.25,
            )

        sessions = store.sleep_sessions(since=datetime.now() - timedelta(days=14))
        parts = [prose]
        if sessions:
            with_stages = [s for s in sessions if s.deep_h is not None]
            if with_stages:
                deep = sum(s.deep_h or 0 for s in with_stages) / len(with_stages)
                rem = sum(s.rem_h or 0 for s in with_stages) / len(with_stages)
                parts.append(
                    f"Across {len(with_stages)} recent nights you averaged {deep:.1f} h deep "
                    f"and {rem:.1f} h REM sleep."
                )
                evidence.append(f"{len(with_stages)} nights with stage data")
            efficiencies = [s.efficiency for s in sessions if s.efficiency is not None]
            if efficiencies:
                mean_efficiency = sum(efficiencies) / len(efficiencies)
                parts.append(f"Sleep efficiency averaged {mean_efficiency:.0f}%.")

        text, scope_violations = _enforce_scope(" ".join(parts))
        details: dict = {"nights": len(sessions)}
        if scope_violations:
            details["scope_violations"] = sorted({v.rule for v in scope_violations})
        return ExpertAnswer(
            expert=self.name,
            answer=text,
            confidence=confidence,
            evidence=evidence,
            details=details,
        )


class ActivityExpert(Expert):
    """Steps, workouts, training load and cardiorespiratory fitness."""

    name = "activity"
    description = "Steps, exercise, workouts and fitness"
    metrics = ("steps", "active_energy", "exercise_minutes", "distance", "vo2max")

    KEYWORDS = [
        "step",
        "steps",
        "walk",
        "run",
        "running",
        "ride",
        "cycling",
        "swim",
        "workout",
        "training",
        "exercise",
        "gym",
        "fitness",
        "active",
        "cardio",
        "strength",
        "treino",
        "caminhada",
    ]

    def score(self, question: str) -> float:
        return keyword_score(question, self.KEYWORDS, per_hit=0.3)

    def answer(
        self,
        question: str,
        client: Any = None,
        vault: Any = None,
    ) -> ExpertAnswer:
        store = self._vault(vault)
        prose, evidence, confidence = metric_report("steps", store)

        workouts = store.workouts(since=datetime.now() - timedelta(days=28))
        parts = [prose] if confidence else []
        if workouts:
            total_minutes = sum(w.duration_min for w in workouts)
            kinds: dict[str, int] = {}
            for workout in workouts:
                kinds[workout.kind or "other"] = kinds.get(workout.kind or "other", 0) + 1
            top = ", ".join(
                f"{name} ×{count}"
                for name, count in sorted(kinds.items(), key=lambda kv: -kv[1])[:3]
            )
            parts.append(
                f"You logged {len(workouts)} workouts in the last 28 days "
                f"({total_minutes:.0f} minutes total): {top}."
            )
            evidence.append(f"{len(workouts)} workouts in 28 days")
            confidence = max(confidence, 0.6)

        if not parts:
            return ExpertAnswer(
                expert=self.name,
                answer="There is no activity data in your vault yet.",
                confidence=0.25,
            )

        text, scope_violations = _enforce_scope(" ".join(parts))
        details = {"workouts": len(workouts)}
        if scope_violations:
            details["scope_violations"] = sorted({v.rule for v in scope_violations})
        return ExpertAnswer(
            expert=self.name,
            answer=text,
            confidence=confidence,
            evidence=evidence,
            details=details,
        )


class NutritionExpert(Expert):
    """Energy, macros and how intake compares to targets."""

    name = "nutrition"
    description = "Calories, macronutrients, meals and hydration"
    metrics = ("dietary_energy", "protein", "carbs", "fat", "fiber", "sodium", "water")

    KEYWORDS = [
        "eat",
        "ate",
        "eating",
        "food",
        "meal",
        "diet",
        "calorie",
        "calories",
        "protein",
        "carb",
        "carbs",
        "fat",
        "fibre",
        "fiber",
        "sodium",
        "salt",
        "sugar",
        "nutrition",
        "hydration",
        "water",
        "comida",
        "dieta",
    ]

    def score(self, question: str) -> float:
        return keyword_score(question, self.KEYWORDS, per_hit=0.3)

    def answer(
        self,
        question: str,
        client: Any = None,
        vault: Any = None,
    ) -> ExpertAnswer:
        from hygeia.nutrition.targets import compare, daily_targets

        store = self._vault(vault)
        meals = store.meals(since=datetime.now() - timedelta(days=14))
        if not meals:
            return ExpertAnswer(
                expert=self.name,
                answer=(
                    "No meals have been logged. Add one with "
                    '`hygeia meals add "2 eggs and oatmeal"` and the nutrition view '
                    "starts working immediately."
                ),
                confidence=0.25,
            )

        logged_days = {local_date(meal.ts) for meal in meals}
        totals: dict[str, float] = {}
        for meal in meals:
            for key, value in meal.totals().items():
                totals[key] = totals.get(key, 0.0) + value
        daily = {key: value / len(logged_days) for key, value in totals.items()}

        targets = daily_targets()
        gaps = compare(daily, targets)
        lines = [
            f"Over {len(logged_days)} logged day(s) you averaged "
            f"{daily.get('kcal', 0):.0f} kcal a day against a {targets.energy_kcal:.0f} kcal "
            f"target.",
            "",
        ]
        lines += [f"- {gap.describe()}" for gap in gaps]

        text, scope_violations = _enforce_scope("\n".join(lines))
        details = {"logged_days": len(logged_days)}
        if scope_violations:
            details["scope_violations"] = sorted({v.rule for v in scope_violations})
        return ExpertAnswer(
            expert=self.name,
            answer=text,
            confidence=0.7 if len(logged_days) >= 5 else 0.5,
            evidence=[
                f"{len(meals)} meals across {len(logged_days)} days",
                targets.basis[0],
            ],
            details=details,
        )
