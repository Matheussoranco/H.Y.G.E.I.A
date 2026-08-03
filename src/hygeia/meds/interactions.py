"""Interaction *flagging* — questions for a pharmacist, never instructions.

Scope, stated plainly: this is a short curated list of well-documented,
frequently-encountered interactions, including the supplement–drug ones that
people are least likely to think of because supplements feel like food. It is
**not** a complete interaction database, it does not know the user's full
history, and a clean result here means nothing was matched — not that a
combination is safe.

Every finding is phrased as something to raise with a pharmacist. That is not
hedging: checking interactions against a complete formulary and a full patient
record is exactly what a pharmacist does, and it is the correct next step.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

Severity = Literal["major", "moderate", "minor"]


@dataclass(frozen=True)
class InteractionRule:
    """One documented pair, with what to ask about."""

    a: str
    b: str
    severity: Severity
    effect: str
    ask: str
    aliases_a: tuple[str, ...] = ()
    aliases_b: tuple[str, ...] = ()


RULES: tuple[InteractionRule, ...] = (
    InteractionRule(
        "warfarin",
        "vitamin k",
        "major",
        "vitamin K opposes warfarin, and swings in intake destabilise INR",
        "ask whether your vitamin K intake needs to stay consistent, and how often INR "
        "should be checked",
        ("coumadin",),
        ("vitamin k1", "phytonadione", "green leafy supplement"),
    ),
    InteractionRule(
        "warfarin",
        "fish oil",
        "moderate",
        "both reduce clotting, which can increase bleeding risk",
        "ask whether the combination is appropriate at your dose",
        ("coumadin",),
        ("omega 3", "omega-3", "epa", "dha"),
    ),
    InteractionRule(
        "warfarin",
        "ibuprofen",
        "major",
        "NSAIDs raise bleeding risk and can irritate the stomach lining",
        "ask which pain reliever is safe for you",
        ("coumadin",),
        ("nsaid", "naproxen", "diclofenac", "aspirin"),
    ),
    InteractionRule(
        "st john's wort",
        "ssri",
        "major",
        "both raise serotonin; combined use risks serotonin syndrome",
        "raise this before taking them together",
        ("hypericum", "st johns wort", "erva de são joão"),
        ("sertraline", "fluoxetine", "escitalopram", "citalopram", "paroxetine"),
    ),
    InteractionRule(
        "st john's wort",
        "oral contraceptive",
        "major",
        "it induces liver enzymes that can reduce contraceptive effectiveness",
        "ask whether additional contraception is needed",
        ("hypericum", "st johns wort"),
        ("contraceptive", "birth control", "ethinylestradiol", "levonorgestrel"),
    ),
    InteractionRule(
        "statin",
        "grapefruit",
        "moderate",
        "grapefruit blocks the enzyme that clears some statins, raising blood levels",
        "ask whether your particular statin is affected",
        ("simvastatin", "atorvastatin", "lovastatin"),
        ("grapefruit juice", "toranja"),
    ),
    InteractionRule(
        "metformin",
        "alcohol",
        "moderate",
        "heavy drinking raises the risk of lactic acidosis and low blood sugar",
        "ask what level of alcohol intake is safe for you",
        (),
        ("ethanol",),
    ),
    InteractionRule(
        "levothyroxine",
        "calcium",
        "moderate",
        "calcium binds levothyroxine in the gut and reduces absorption",
        "ask how many hours apart the two should be taken",
        ("synthroid", "euthyrox"),
        ("calcium carbonate", "calcium citrate", "antacid"),
    ),
    InteractionRule(
        "levothyroxine",
        "iron",
        "moderate",
        "iron binds levothyroxine in the gut and reduces absorption",
        "ask how many hours apart the two should be taken",
        ("synthroid", "euthyrox"),
        ("ferrous sulfate", "ferrous", "iron supplement"),
    ),
    InteractionRule(
        "ace inhibitor",
        "potassium",
        "major",
        "both raise blood potassium, which can affect heart rhythm",
        "ask whether your potassium should be monitored",
        ("lisinopril", "enalapril", "ramipril", "losartan", "valsartan"),
        ("potassium chloride", "salt substitute", "potassium supplement"),
    ),
    InteractionRule(
        "ssri",
        "nsaid",
        "moderate",
        "the combination raises the risk of gastrointestinal bleeding",
        "ask whether stomach protection is warranted",
        ("sertraline", "fluoxetine", "escitalopram", "citalopram"),
        ("ibuprofen", "naproxen", "diclofenac", "aspirin"),
    ),
    InteractionRule(
        "benzodiazepine",
        "opioid",
        "major",
        "combined sedation can suppress breathing",
        "this pairing carries a boxed warning — confirm it is intended",
        ("diazepam", "alprazolam", "clonazepam", "lorazepam"),
        ("oxycodone", "morphine", "tramadol", "codeine", "fentanyl"),
    ),
    InteractionRule(
        "metformin",
        "vitamin b12",
        "minor",
        "long-term metformin can lower B12 absorption",
        "ask whether periodic B12 testing is worthwhile",
        (),
        ("b12", "cobalamin"),
    ),
)


@dataclass
class InteractionFlag:
    """A matched pair, phrased as a question rather than a directive."""

    left: str
    right: str
    severity: Severity
    effect: str
    message: str
    evidence: list[str] = field(default_factory=list)


def _terms(rule_side: str, aliases: tuple[str, ...]) -> list[str]:
    return [rule_side, *aliases]


def _matches(name: str, terms: list[str]) -> str | None:
    """Return the term that matched ``name``, if any (word-boundary aware)."""
    lowered = name.casefold()
    for term in terms:
        if re.search(rf"\b{re.escape(term.casefold())}", lowered):
            return term
    return None


def check(names: list[str]) -> list[InteractionFlag]:
    """Flag documented interactions among a list of medication/supplement names."""
    cleaned = [n.strip() for n in names if n and n.strip()]
    flags: list[InteractionFlag] = []
    seen: set[tuple[str, str]] = set()

    for rule in RULES:
        left_terms = _terms(rule.a, rule.aliases_a)
        right_terms = _terms(rule.b, rule.aliases_b)

        left_hit = next((n for n in cleaned if _matches(n, left_terms)), None)
        right_hit = next((n for n in cleaned if _matches(n, right_terms)), None)
        if left_hit is None or right_hit is None or left_hit == right_hit:
            continue

        key = tuple(sorted((left_hit.casefold(), right_hit.casefold())))
        if key in seen:
            continue
        seen.add(key)

        flags.append(
            InteractionFlag(
                left=left_hit,
                right=right_hit,
                severity=rule.severity,
                effect=rule.effect,
                message=(
                    f"{left_hit} + {right_hit} ({rule.severity}): {rule.effect}. "
                    f"When you next speak to a pharmacist, {rule.ask}."
                ),
                evidence=[f"matched rule {rule.a} × {rule.b}"],
            )
        )

    order = {"major": 0, "moderate": 1, "minor": 2}
    flags.sort(key=lambda f: order[f.severity])
    return flags


def check_vault(vault=None, extra: list[str] | None = None) -> list[InteractionFlag]:
    """Check every active medication in the vault, plus any extra names."""
    if vault is None:
        from hygeia.vault.store import get_vault

        vault = get_vault()
    names = [m.name for m in vault.medications(active_only=True)]
    return check(names + (extra or []))


def interactions_markdown(flags: list[InteractionFlag]) -> str:
    """Render flags, always with the scope caveat attached."""
    if not flags:
        return (
            "No interactions matched HYGEIA's flag list. That list is short and "
            "curated — it is not a complete interaction database, so it cannot tell "
            "you a combination is safe. A pharmacist can check your full list properly."
        )
    lines = ["## Interactions to ask about", ""]
    for flag in flags:
        lines.append(f"- **{flag.severity.upper()}** — {flag.message}")
    lines += [
        "",
        "These are conversation starters for a pharmacist or prescriber, not "
        "instructions. Do not stop or change anything on the strength of this list.",
    ]
    return "\n".join(lines)
