"""Lab report → :class:`~hygeia.core.records.LabPanel`.

Symbolic-first, like the rest of HYGEIA: most lab documents are tabular text
(``Haemoglobin  14.2  g/dL  13.5–17.5``) and a regex reads them exactly, with
no model, no network, and no chance of a hallucinated value. The LLM is only
asked when the regex finds nothing recognisable — a scanned photo, or a layout
the pattern does not cover.

That ordering matters more here than anywhere else in the system: a misread
lab value is the one error in this codebase that could plausibly send someone
to the wrong appointment.
"""

from __future__ import annotations

import logging
import re
from datetime import date
from pathlib import Path
from typing import Any

from hygeia.analysis.reference import LAB_RANGES, range_for
from hygeia.core.records import LabPanel, LabResult, parse_date
from hygeia.llm.prompts import VISION_SYSTEM
from hygeia.llm.structured import coerce_float, extract_json_list
from hygeia.vision.ocr import ocr_text, read_document

logger = logging.getLogger(__name__)

# Analyte, value, optional unit, optional reference interval.
#
# The value is the *first* standalone number on the line, not the last. Letting
# the name group run greedily past it makes "Haemoglobin 14.2 g/dL 13.5 - 17.5"
# parse as a haemoglobin of 17.5 — the upper reference bound reported as the
# patient's result. Hence the negative lookahead pinning the value token and
# the non-greedy name that has to stop at the first number.
_LINE = re.compile(
    r"^\s*(?P<name>\S.*?)\s*[:\t ]\s*"
    r"(?P<value>-?\d+(?:[.,]\d+)?)(?![\d.,])"
    r"(?:\s*(?P<unit>[A-Za-zµ%][A-Za-zµ%/·^0-9.\-³²]{0,14}))?"
    r"(?:\s*[(\[]?\s*(?:ref(?:erence)?\s*(?:range|interval)?\s*[:=]?)?\s*"
    r"(?P<low>-?\d+(?:[.,]\d+)?)\s*(?:-|–|—|to|a)\s*(?P<high>-?\d+(?:[.,]\d+)?)"
    r"\s*[)\]]?)?"
    r"\s*(?P<flag>\b(?:H|L|HIGH|LOW|ABNORMAL)\b)?\s*$",
    re.IGNORECASE,
)

_DATE = re.compile(
    r"(?:collect(?:ed|ion)|drawn|date|data|coleta)\s*[:\s]\s*"
    r"(\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4})",
    re.IGNORECASE,
)

# Lines that look like results but are page furniture.
_NOISE = re.compile(
    r"\b(?:page|phone|fax|tel|cpf|mrn|patient|paciente|address|endereço|"
    r"account|order|accession|printed|report|laborat)\b",
    re.IGNORECASE,
)


def _number(text: str) -> float:
    """Parse a number that may use a comma as the decimal separator."""
    cleaned = text.strip()
    if "," in cleaned and "." not in cleaned:
        cleaned = cleaned.replace(",", ".")
    else:
        cleaned = cleaned.replace(",", "")
    return float(cleaned)


# Printed spellings that contain another analyte's name but mean something
# else: "Haemoglobin A1c" would otherwise match haemoglobin.
_ANALYTE_ALIASES: dict[str, str] = {
    "haemoglobin a1c": "hba1c",
    "hemoglobin a1c": "hba1c",
    "glycated haemoglobin": "hba1c",
    "glycated hemoglobin": "hba1c",
    "glycosylated haemoglobin": "hba1c",
    "glycosylated hemoglobin": "hba1c",
}


def _canonical_analyte(name: str) -> str:
    """Match a printed analyte name to the one HYGEIA uses, if it knows it."""
    cleaned = " ".join(name.strip().strip(":").split())
    key = cleaned.casefold()
    if key in _ANALYTE_ALIASES:
        return _ANALYTE_ALIASES[key]
    if key in LAB_RANGES:
        return cleaned
    for known in sorted(LAB_RANGES, key=len, reverse=True):
        if key.startswith(known) or known in key:
            return known
    return cleaned


def parse_lab_text(text: str) -> list[LabResult]:
    """Extract lab results from the text of a report."""
    results: list[LabResult] = []
    seen: set[str] = set()

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if len(line) < 4 or _NOISE.search(line):
            continue
        # A collection-date line ("Collected: 2026-02-20") otherwise parses as
        # an analyte called "Collected" with a value of 2026.
        if _DATE.search(line):
            continue
        match = _LINE.match(line)
        if match is None:
            continue

        name = _canonical_analyte(match.group("name"))
        # Reject anything that does not look like an analyte name: no letters,
        # or long enough that the pattern clearly swallowed a sentence.
        if not name or len(name) > 44 or not any(c.isalpha() for c in name):
            continue
        if name.casefold() in seen:
            continue

        try:
            value = _number(match.group("value"))
        except ValueError:
            continue

        low = high = None
        if match.group("low") and match.group("high"):
            try:
                low = _number(match.group("low"))
                high = _number(match.group("high"))
            except ValueError:
                low = high = None

        # No printed interval? Fall back to the built-in reference range so the
        # result is still judged rather than silently marked "unknown".
        if low is None and high is None:
            fallback = range_for(name)
            if fallback is not None:
                low, high = fallback.low, fallback.high

        result = LabResult(
            analyte=name,
            value=value,
            unit=(match.group("unit") or "").strip(),
            ref_low=low,
            ref_high=high,
        )
        result.evaluate()
        results.append(result)
        seen.add(name.casefold())

    return results


def _collected_date(text: str) -> date:
    match = _DATE.search(text)
    if match:
        return parse_date(match.group(1)) or date.today()
    return date.today()


def _llm_results(text: str, client: Any = None) -> list[LabResult]:
    """Ask a model to structure a report the regex could not read."""
    from hygeia.llm.client import get_client

    client = client or get_client("fast")
    if not client.available:
        return []

    prompt = (
        "Extract every laboratory result from this report as a JSON array. Each "
        'element: {"analyte": str, "value": number, "unit": str, "ref_low": '
        'number|null, "ref_high": number|null}. Use null when a value is not '
        "legible. Do not include patient identifiers. Report text:\n\n" + text[:8000]
    )
    raw = client.ask(prompt, system=VISION_SYSTEM)
    out: list[LabResult] = []
    for entry in extract_json_list(raw):
        if not isinstance(entry, dict) or not entry.get("analyte"):
            continue
        result = LabResult(
            analyte=_canonical_analyte(str(entry["analyte"])),
            value=coerce_float(entry.get("value")),
            unit=str(entry.get("unit") or ""),
            ref_low=coerce_float(entry["ref_low"]) if entry.get("ref_low") is not None else None,
            ref_high=(
                coerce_float(entry["ref_high"]) if entry.get("ref_high") is not None else None
            ),
            note="extracted by model",
        )
        result.evaluate()
        out.append(result)
    return out


def read_lab_report(
    path: str | Path,
    client: Any = None,
    panel_name: str = "",
) -> LabPanel:
    """Read a lab report (PDF, image, or text file) into a panel."""
    target = Path(path)
    text = ocr_text(target)

    results = parse_lab_text(text) if text else []
    source = "vision:text"

    if not results:
        # Either there was no text layer, or the layout defeated the pattern.
        text = text or read_document(
            target,
            "Transcribe this laboratory report exactly, preserving the table layout.",
            system=VISION_SYSTEM,
            client=client,
        )
        if text:
            results = parse_lab_text(text)
            source = "vision:ocr"
        if not results and text:
            results = _llm_results(text, client)
            source = "vision:llm"

    panel = LabPanel(
        collected=_collected_date(text) if text else date.today(),
        panel_name=panel_name or target.stem,
        results=results,
        source=source,
        notes="" if results else "no results could be read from this file",
    )
    return panel


def panel_markdown(panel: LabPanel) -> str:
    """Render a panel, abnormal results first and clearly marked."""
    if not panel.results:
        return f"**{panel.panel_name}** — nothing could be read from this report."

    lines = [
        f"## {panel.panel_name} — {panel.collected.isoformat()}",
        "",
        "| Analyte | Value | Reference | Flag |",
        "|---|---|---|---|",
    ]
    order = {"critical": 0, "high": 1, "low": 2, "normal": 3, "unknown": 4}
    for result in sorted(panel.results, key=lambda r: order.get(r.flag, 5)):
        if result.ref_low is not None and result.ref_high is not None:
            reference = f"{result.ref_low:g}–{result.ref_high:g}"
        elif result.ref_high is not None:
            reference = f"<{result.ref_high:g}"
        elif result.ref_low is not None:
            reference = f">{result.ref_low:g}"
        else:
            reference = "—"
        mark = {"high": "▲ high", "low": "▼ low", "critical": "‼ critical", "normal": "ok"}.get(
            result.flag, "?"
        )
        lines.append(
            f"| {result.analyte} | {result.value:g} {result.unit} | {reference} | {mark} |"
        )

    abnormal = panel.abnormal()
    if abnormal:
        names = ", ".join(r.analyte for r in abnormal)
        lines += [
            "",
            f"{len(abnormal)} result(s) outside the stated range: {names}. "
            "Out-of-range does not mean abnormal for you — reference intervals are "
            "population ranges, and your clinician reads them alongside everything else.",
        ]
    return "\n".join(lines)
