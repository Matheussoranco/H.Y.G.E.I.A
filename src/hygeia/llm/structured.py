"""Tolerant JSON extraction from model output.

Models wrap JSON in prose, fence it in ``` blocks, or emit trailing commas.
Rather than demanding well-formed output (and losing the whole response when a
model adds "Here is the JSON:"), these helpers dig the structure out and return
a safe default when there genuinely isn't one.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


def _strip_fences(text: str) -> str:
    match = _FENCE.search(text)
    return match.group(1) if match else text


def _balanced_span(text: str, open_ch: str, close_ch: str) -> str:
    """Return the first balanced ``open_ch … close_ch`` span, or ''.

    Brace counting is string-aware so a ``}`` inside a JSON string value does
    not close the object early.
    """
    start = text.find(open_ch)
    if start == -1:
        return ""
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == open_ch:
            depth += 1
        elif char == close_ch:
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    return ""


def _loads(candidate: str) -> Any:
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        # One common repair: trailing commas before a closing brace/bracket.
        repaired = re.sub(r",(\s*[}\]])", r"\1", candidate)
        try:
            return json.loads(repaired)
        except json.JSONDecodeError:
            return None


def extract_json(text: str, default: dict[str, Any] | None = None) -> dict[str, Any]:
    """Pull the first JSON object out of ``text``; ``default`` (or {}) if none."""
    fallback: dict[str, Any] = {} if default is None else default
    if not text:
        return fallback
    body = _strip_fences(text)
    for candidate in (body.strip(), _balanced_span(body, "{", "}")):
        if not candidate:
            continue
        parsed = _loads(candidate)
        if isinstance(parsed, dict):
            return parsed
    logger.debug("no JSON object found in model output")
    return fallback


def extract_json_list(text: str) -> list[Any]:
    """Pull the first JSON array out of ``text``; ``[]`` if none.

    Also accepts an object that wraps a single array (``{"items": [...]}``),
    which models produce roughly half the time when asked for a list.
    """
    if not text:
        return []
    body = _strip_fences(text)
    for candidate in (body.strip(), _balanced_span(body, "[", "]")):
        if not candidate:
            continue
        parsed = _loads(candidate)
        if isinstance(parsed, list):
            return parsed
    wrapper = extract_json(text)
    for value in wrapper.values():
        if isinstance(value, list):
            return value
    return []


def coerce_float(value: Any, default: float = 0.0) -> float:
    """Parse a number out of whatever the model returned ('72 bpm' → 72.0)."""
    if isinstance(value, (int, float)):
        return float(value)
    match = re.search(r"-?\d+(?:\.\d+)?", str(value or ""))
    return float(match.group()) if match else default
