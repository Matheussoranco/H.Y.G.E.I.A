"""Reading text and meaning out of images and PDFs.

Three routes, tried in order of privacy cost:

1. **Embedded PDF text** (pymupdf) — free, exact, never leaves the machine.
2. **Local OCR** (pytesseract) — free, approximate, never leaves the machine.
3. **A hosted vision model** — accurate on photographs, but the image goes to
   a third party, and a photo of a lab report cannot be redacted the way text
   can. Gated behind ``privacy.allow_image_egress``, which is off by default.

Every function degrades to an empty string rather than raising, so a missing
optional dependency turns a feature off instead of breaking the run.
"""

from __future__ import annotations

import base64
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_MEDIA_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
}

IMAGE_SUFFIXES = frozenset(_MEDIA_TYPES)


def capabilities() -> dict[str, bool]:
    """Which reading routes are actually installed."""
    out = {"pdf_text": False, "local_ocr": False, "hosted_vision": False}
    try:
        import fitz  # noqa: F401  (pymupdf)

        out["pdf_text"] = True
    except ImportError:
        pass
    try:
        import pytesseract  # noqa: F401
        from PIL import Image  # noqa: F401

        out["local_ocr"] = True
    except ImportError:
        pass
    try:
        import anthropic  # noqa: F401

        from hygeia.config import settings

        out["hosted_vision"] = (
            settings.privacy.allow_image_egress and not settings.privacy.local_only
        )
    except ImportError:
        pass
    return out


def pdf_text(path: str | Path) -> str:
    """Extract embedded text from a PDF. Empty if scanned or unavailable."""
    try:
        import fitz
    except ImportError:
        logger.debug("pymupdf not installed; cannot read PDF text from %s", path)
        return ""
    try:
        with fitz.open(str(path)) as document:
            return "\n".join(page.get_text() for page in document)
    except Exception:
        logger.exception("could not read PDF text from %s", path)
        return ""


def image_text(path: str | Path) -> str:
    """Run local OCR over an image. Empty if pytesseract is unavailable."""
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        logger.debug("pytesseract/Pillow not installed; cannot OCR %s locally", path)
        return ""
    try:
        with Image.open(str(path)) as image:
            return pytesseract.image_to_string(image)
    except Exception:
        # A missing tesseract *binary* raises at call time, not import time.
        logger.exception("local OCR failed on %s", path)
        return ""


def pdf_ocr(path: str | Path) -> str:
    """Run local OCR over scanned PDF pages when both optional tools exist."""
    try:
        import fitz
        import pytesseract
        from PIL import Image
    except ImportError:
        logger.debug("pymupdf/pytesseract/Pillow not installed; cannot OCR scanned PDF %s", path)
        return ""

    try:
        pages: list[str] = []
        with fitz.open(str(path)) as document:
            scale = fitz.Matrix(2, 2)
            for page in document:
                pixmap = page.get_pixmap(matrix=scale, alpha=False)
                image = Image.frombytes("RGB", [pixmap.width, pixmap.height], pixmap.samples)
                pages.append(pytesseract.image_to_string(image))
        return "\n".join(pages)
    except Exception:
        # A missing tesseract binary raises at call time, not import time.
        logger.exception("local PDF OCR failed on %s", path)
        return ""


def ocr_text(path: str | Path) -> str:
    """Best available local text extraction for a PDF or image."""
    target = Path(path)
    if target.suffix.lower() == ".pdf":
        text = pdf_text(target)
        if text.strip():
            return text
        logger.debug("no embedded text in %s; it is probably a scan", target)
        return pdf_ocr(target)
    if target.suffix.lower() in IMAGE_SUFFIXES:
        return image_text(target)
    try:
        return target.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        logger.debug("could not read text file %s: %s", target, exc)
        return ""


def describe_image(
    path: str | Path,
    prompt: str,
    system: str = "",
    client: Any = None,
    max_tokens: int = 2048,
) -> str:
    """Ask a vision model about an image, subject to the privacy gate.

    Returns an empty string when the gate is closed or no vision backend is
    installed — callers must already handle "no model available", so this needs
    no separate failure mode.
    """
    from hygeia.config import settings
    from hygeia.llm.client import AnthropicClient, _log_egress, get_client
    from hygeia.privacy.redact import redact

    target = Path(path)
    media_type = _MEDIA_TYPES.get(target.suffix.lower())
    if media_type is None:
        logger.debug("unsupported image type for %s", target)
        return ""

    if settings.privacy.local_only:
        logger.warning("privacy.local_only is set — not sending %s to a model", target.name)
        return ""
    if not settings.privacy.allow_image_egress:
        logger.warning(
            "privacy.allow_image_egress is off — not sending %s to a hosted model. "
            "Set HYGEIA_PRIVACY__ALLOW_IMAGE_EGRESS=true to permit it.",
            target.name,
        )
        return ""

    client = client or get_client()
    if not isinstance(client, AnthropicClient) or not client.available:
        logger.debug(
            "no hosted vision backend available for %s (client=%s)",
            target,
            type(client).__name__,
        )
        return ""

    try:
        payload = base64.standard_b64encode(target.read_bytes()).decode("ascii")
    except OSError:
        logger.exception("could not read image bytes from %s", target)
        return ""

    sent_prompt = redact(prompt) if settings.privacy.redact_before_egress else prompt
    sent_system = redact(system) if settings.privacy.redact_before_egress else system
    try:
        _log_egress(
            [{"role": "user", "content": prompt}],
            system,
            [{"role": "user", "content": sent_prompt}],
            sent_system,
            purpose="anthropic vision",
            extra_characters=len(payload),
        )
        return client.complete_image(
            payload_b64=payload,
            media_type=media_type,
            prompt=sent_prompt,
            system=sent_system,
            max_tokens=max_tokens,
        )
    except Exception:
        logger.exception("vision call failed for %s", target)
        return ""


def read_document(path: str | Path, prompt: str, system: str = "", client: Any = None) -> str:
    """Local text first; fall back to a vision model only if that came up empty.

    This ordering is the whole privacy story of the module: a text-layer PDF
    from a lab portal never touches the network, and only an actual photograph
    can trigger an upload — and only with the gate open.
    """
    text = ocr_text(path)
    if text.strip():
        return text
    logger.warning(
        "local text extraction yielded nothing for %s; falling back to hosted "
        "vision (requires privacy.allow_image_egress)",
        path,
    )
    described = describe_image(path, prompt, system=system, client=client)
    if not described.strip():
        logger.warning(
            "both local extraction and hosted vision yielded nothing for %s",
            path,
        )
    return described
