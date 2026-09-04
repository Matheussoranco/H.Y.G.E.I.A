"""Vision package: read lab reports and meals out of images and PDFs."""

from hygeia.vision.lab_report import panel_markdown, parse_lab_text, read_lab_report
from hygeia.vision.meal import estimate_meal, meal_markdown, parse_meal_text, read_meal_photo
from hygeia.vision.ocr import (
    capabilities,
    describe_image,
    image_text,
    ocr_text,
    pdf_ocr,
    read_document,
)

__all__ = [
    "capabilities",
    "describe_image",
    "estimate_meal",
    "image_text",
    "meal_markdown",
    "ocr_text",
    "panel_markdown",
    "parse_lab_text",
    "parse_meal_text",
    "pdf_ocr",
    "read_document",
    "read_lab_report",
    "read_meal_photo",
]
