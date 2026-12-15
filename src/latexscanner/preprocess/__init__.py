"""Image preprocessing: render, deskew, denoise (M1: rendering only)."""

from __future__ import annotations

from latexscanner.preprocess.render import (
    IMAGE_SUFFIXES,
    SUPPORTED_SUFFIXES,
    document_to_images,
    image_dpi,
    load_image,
    render_pdf_pages,
)

__all__ = [
    "IMAGE_SUFFIXES",
    "SUPPORTED_SUFFIXES",
    "document_to_images",
    "image_dpi",
    "load_image",
    "render_pdf_pages",
]
