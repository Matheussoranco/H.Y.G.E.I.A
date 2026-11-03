"""PHI redaction — strip direct identifiers before a prompt leaves the machine.

This targets the HIPAA Safe Harbor direct identifiers that actually show up in
a personal health record: names, dates of birth, record numbers, contact
details, and government IDs.  It is deliberately regex-based and conservative,
and it is *not* a de-identification guarantee — health data is re-identifiable
from the measurements themselves, which is exactly why
``privacy.local_only`` exists for anyone who needs a real guarantee.

What it does buy you: a lab PDF pasted into a prompt no longer carries the
patient's name and MRN to a third party, while the clinically relevant numbers
survive intact.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Order matters: the more specific patterns run first so that, e.g., an MRN is
# not partially consumed by the generic long-number rule.
_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "email",
        re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
        "[EMAIL]",
    ),
    (
        "ssn",
        re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
        "[SSN]",
    ),
    (
        "cpf",  # Brazilian national ID — the author's locale.
        re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b"),
        "[CPF]",
    ),
    (
        # Unpunctuated CPF — requires the label so it cannot consume clinical
        # measurements (11 bare digits are rare out of context, but a loose
        # number does not prove it is a CPF).
        "cpf_digits",
        re.compile(r"\bCPF\s*[:#]?\s*\d{11}\b", re.I),
        "[CPF]",
    ),
    (
        # Brazilian RG — requires the label; the format varies by state.
        "rg",
        re.compile(r"\bR\.?\s?G\.?\s*[:#]?\s*\d{1,2}\.?\d{3}\.?\d{3}\s?-?\s?[\dXx]\b", re.I),
        "[RG]",
    ),
    (
        # CNS / SUS card: 15 digits. Labelled forms run first; the bare form
        # (last) catches the number without a label — 15 consecutive digits do
        # not occur in clinical measurements.
        "cns",
        re.compile(r"\bCNS\s*[:#]?\s*\d{15}\b", re.I),
        "[CNS]",
    ),
    (
        "sus_card",
        re.compile(
            r"\b(?:cart[ãa]o(?:\s+nacional\s+de\s+sa[úu]de)?(?:\s+SUS)?|SUS)"
            r"\s*(?:n[úu]mero|num|nº|no|#)?\s*[:#]?\s*\d{15}\b",
            re.I,
        ),
        "[SUS]",
    ),
    (
        "cns_bare",
        re.compile(r"(?<!\d)[12789]\d{14}(?!\d)"),
        "[CNS]",
    ),
    (
        "mrn",
        re.compile(r"\b(?:MRN|Record\s*(?:No|Number|#)|Patient\s*ID)\s*[:#]?\s*[\w-]+", re.I),
        "[MRN]",
    ),
    (
        "dob",
        re.compile(
            r"\b(?:DOB|Date\s+of\s+Birth|Born)\s*[:.]?\s*"
            r"\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}\b",
            re.I,
        ),
        "[DOB]",
    ),
    (
        "phone",
        re.compile(r"(?<!\d)(?:\+\d{1,3}[\s-]?)?(?:\(\d{2,4}\)[\s-]?)?\d{3,5}[\s-]\d{4}(?!\d)"),
        "[PHONE]",
    ),
    (
        "name_label",
        re.compile(
            r"\b(?:Patient|Name|Nome|Paciente)\s*[:]\s*[A-Z][\w'’-]*(?:\s+[A-Z][\w'’-]*){0,3}",
            re.U,
        ),
        "[NAME]",
    ),
    (
        "address",
        re.compile(
            r"\b\d{1,5}\s+[A-Z][\w'’-]*(?:\s+[A-Z][\w'’-]*)*\s+"
            r"(?:Street|St|Avenue|Ave|Road|Rd|Lane|Ln|Drive|Dr|Boulevard|Blvd|Rua|Av)\b\.?",
            re.I,
        ),
        "[ADDRESS]",
    ),
    (
        "postcode",
        re.compile(r"\b\d{5}-\d{3}\b|\b[A-Z]{1,2}\d[A-Z\d]?\s?\d[A-Z]{2}\b"),
        "[POSTCODE]",
    ),
    (
        "insurance",
        re.compile(r"\b(?:Policy|Member|Insurance)\s*(?:No|Number|ID|#)?\s*[:#]\s*[\w-]+", re.I),
        "[INSURANCE]",
    ),
]


@dataclass
class RedactionReport:
    """What was removed, so the caller can log egress without logging PHI."""

    text: str = ""
    counts: dict[str, int] = field(default_factory=dict)

    def total(self) -> int:
        return sum(self.counts.values())

    def summary(self) -> str:
        if not self.counts:
            return "no identifiers found"
        return ", ".join(f"{kind}×{n}" for kind, n in sorted(self.counts.items()))


def redact_report(text: str) -> RedactionReport:
    """Redact ``text`` and report which identifier classes were hit."""
    if not text:
        return RedactionReport(text="")
    counts: dict[str, int] = {}
    out = text
    for kind, pattern, placeholder in _PATTERNS:
        out, hits = pattern.subn(placeholder, out)
        if hits:
            counts[kind] = counts.get(kind, 0) + hits
    return RedactionReport(text=out, counts=counts)


def redact(text: str) -> str:
    """Return ``text`` with direct identifiers replaced by placeholders."""
    return redact_report(text).text
