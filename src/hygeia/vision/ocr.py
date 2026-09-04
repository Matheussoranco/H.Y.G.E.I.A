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
        logger.debug("pymupdf not installed; cannot read PDF text")
        return ""
    try:
        with fitz.open(str(path)) as document:
            return "\n".join(page.get_text() for page in document)
    except Exception as exc:
        logger.warning("could not read PDF %s: %s", path, exc)
        return ""


def image_text(path: str | Path) -> str:
    """Run local OCR over an image. Empty if pytesseract is unavailable."""
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        logger.debug("pytesseract/Pillow not installed; cannot OCR locally")
        return ""
    try:
        with Image.open(str(path)) as image:
            return pytesseract.image_to_string(image)
    except Exception as exc:
        # A missing tesseract *binary* raises at call time, not import time.
        logger.warning("local OCR failed on %s: %s", path, exc)
        return ""


def pdf_ocr(path: str | Path) -> str:
    """Run local OCR over scanned PDF pages when both optional tools exist."""
    try:
        import fitz
        import pytesseract
        from PIL import Image
    except ImportError:
        logger.debug("pymupdf/pytesseract/Pillow not installed; cannot OCR scanned PDF")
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
    except Exception as exc:
        # A missing tesseract binary raises at call time, not import time.
        logger.warning("local PDF OCR failed on %s: %s", path, exc)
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
    except OSError:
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
        return ""

    try:
        payload = base64.standard_b64encode(target.read_bytes()).decode("ascii")
    except OSError as exc:
        logger.warning("could not read %s: %s", target, exc)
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
        response = client._sdk().messages.create(
            model=client.model,
            max_tokens=max_tokens,
            system=sent_system or None,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": media_type,
                                "data": payload,
                            },
                        },
                        {"type": "text", "text": sent_prompt},
                    ],
                }
            ],
        )
        return "".join(block.text for block in response.content if block.type == "text")
    except Exception as exc:
        logger.warning("vision call failed for %s: %s", target, exc)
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
    return describe_image(path, prompt, system=system, client=client)
