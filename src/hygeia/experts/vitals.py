"""Vitals and laboratory experts."""

from __future__ import annotations

from typing import Any

from hygeia.core.metrics import canonical_metric
from hygeia.experts.base import Expert, ExpertAnswer, keyword_score, metric_report
from hygeia.safety.constitution import enforce as _enforce_scope

_VITAL_WORDS = {
    "heart rate": "heart_rate",
    "resting heart": "resting_heart_rate",
    "rhr": "resting_heart_rate",
    "pulse": "heart_rate",
    "hrv": "hrv",
    "variability": "hrv",
    "blood pressure": "systolic_bp",
    "systolic": "systolic_bp",
    "diastolic": "diastolic_bp",
    "oxygen": "spo2",
    "spo2": "spo2",
    "saturation": "spo2",
    "temperature": "body_temperature",
    "fever": "body_temperature",
    "breathing": "respiratory_rate",
    "respiratory": "respiratory_rate",
    "vo2": "vo2max",
    "glucose": "glucose",
    "sugar": "glucose",
    "weight": "weight",
    "bmi": "bmi",
    "body fat": "body_fat",
}


class VitalsExpert(Expert):
    """Heart rate, blood pressure, oxygen, temperature, weight, glucose."""

    name = "vitals"
    description = "Vital signs and body measurements from wearables and cuffs"
    metrics = (
        "heart_rate",
        "resting_heart_rate",
        "hrv",
        "systolic_bp",
        "diastolic_bp",
        "spo2",
        "body_temperature",
        "respiratory_rate",
        "weight",
        "bmi",
        "body_fat",
        "glucose",
        "vo2max",
    )

    def _target(self, question: str) -> str | None:
        text = question.lower()
        # Longest phrase wins: "resting heart rate" must not be swallowed by
        # the "heart rate" entry, which would silently answer about the wrong
        # metric while looking entirely correct.
        for phrase in sorted(_VITAL_WORDS, key=len, reverse=True):
            if phrase in text:
                return _VITAL_WORDS[phrase]
        direct = canonical_metric(text.strip())
        return direct if direct in self.metrics else None

    def score(self, question: str) -> float:
        if self._target(question) is None:
            return 0.0
        return keyword_score(question, list(_VITAL_WORDS), base=0.35, per_hit=0.2)

    def answer(
        self,
        question: str,
        client: Any = None,
        vault: Any = None,
    ) -> ExpertAnswer:
        metric = self._target(question)
        if metric is None:
            return ExpertAnswer(expert=self.name)

        prose, evidence, confidence = metric_report(metric, self._vault(vault))

        # Blood pressure is a pair; reporting one number alone is misleading.
        if metric in {"systolic_bp", "diastolic_bp"}:
            other = "diastolic_bp" if metric == "systolic_bp" else "systolic_bp"
            other_prose, other_evidence, _ = metric_report(other, self._vault(vault))
            if other_evidence:
                prose = f"{prose} {other_prose}"
                evidence += other_evidence

        prose, scope_violations = _enforce_scope(prose)
        details: dict = {"metric": metric}
        if scope_violations:
            details["scope_violations"] = sorted({v.rule for v in scope_violations})
        return ExpertAnswer(
            expert=self.name,
            answer=prose,
            confidence=confidence,
            evidence=evidence,
            details=details,
        )


class LabsExpert(Expert):
    """Blood work and other laboratory results."""

    name = "labs"
    description = "Laboratory panels: what was measured, and how it compares"
    metrics = ()

    KEYWORDS = [
        "lab",
        "blood test",
        "blood work",
        "bloodwork",
        "panel",
        "cholesterol",
        "ldl",
        "hdl",
        "triglyceride",
        "hba1c",
        "a1c",
        "ferritin",
        "haemoglobin",
        "hemoglobin",
        "tsh",
        "thyroid",
        "vitamin d",
        "b12",
        "creatinine",
        "liver",
        "kidney",
        "exame",
    ]

    def score(self, question: str) -> float:
        return keyword_score(question, self.KEYWORDS, per_hit=0.35)

    def answer(
        self,
        question: str,
        client: Any = None,
        vault: Any = None,
    ) -> ExpertAnswer:
        from hygeia.vision.lab_report import panel_markdown

        store = self._vault(vault)
        panels = store.lab_panels()
        if not panels:
            return ExpertAnswer(
                expert=self.name,
                answer=(
                    "There are no lab panels in your vault. Add one with "
                    "`hygeia labs read <file.pdf>`, or import a FHIR export from your "
                    "patient portal."
                ),
                confidence=0.3,
            )

        latest = panels[-1]
        text = panel_markdown(latest)

        # If the question names an analyte, lead with that result specifically.
        lowered = question.lower()
        named = next(
            (r for r in latest.results if r.analyte and r.analyte.casefold() in lowered), None
        )
        if named is not None:
            reference = (
                f"{named.ref_low:g}–{named.ref_high:g}"
                if named.ref_low is not None and named.ref_high is not None
                else "no reference on file"
            )
            text = (
                f"**{named.analyte}: {named.value:g} {named.unit}** "
                f"(reference {reference}, flagged *{named.flag}*) from your panel on "
                f"{latest.collected.isoformat()}.\n\n" + text
            )

        abnormal = latest.abnormal()
        text, scope_violations = _enforce_scope(text)
        details = {"panel_id": latest.id}
        if scope_violations:
            details["scope_violations"] = sorted({v.rule for v in scope_violations})
        return ExpertAnswer(
            expert=self.name,
            answer=text,
            confidence=0.8 if named is not None else 0.65,
            evidence=[
                f"panel collected {latest.collected.isoformat()}",
                f"{len(latest.results)} results, {len(abnormal)} outside range",
            ],
            details=details,
        )
