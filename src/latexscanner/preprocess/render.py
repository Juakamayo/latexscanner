"""Page rendering: PDF pages and image files -> RGB PIL images."""

from __future__ import annotations

from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image

from latexscanner.errors import UnsupportedDocumentError

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}
PDF_SUFFIXES = {".pdf"}
SUPPORTED_SUFFIXES = PDF_SUFFIXES | IMAGE_SUFFIXES

DEFAULT_IMAGE_DPI = 96.0


def load_image(path: Path) -> Image.Image:
    """Load an image file as RGB, validating that it is readable."""

    try:
        with Image.open(path) as image:
            return image.convert("RGB")
    except Exception as exc:  # Pillow raises several unrelated error types
        raise UnsupportedDocumentError(f"No se pudo leer la imagen '{path.name}': {exc}") from exc


def image_dpi(path: Path) -> float:
    """Best-effort DPI of an image file (used to convert px to points)."""

    try:
        with Image.open(path) as image:
            dpi = image.info.get("dpi")
    except Exception:
        return DEFAULT_IMAGE_DPI
    if isinstance(dpi, tuple) and dpi and dpi[0]:
        return float(dpi[0])
    if isinstance(dpi, (int, float)) and dpi:
        return float(dpi)
    return DEFAULT_IMAGE_DPI


def render_pdf_pages(path: Path, dpi: int = 200) -> list[Image.Image]:
    """Render every PDF page to an RGB image at ``dpi``."""

    try:
        pdf = pdfium.PdfDocument(str(path))
    except Exception as exc:
        raise UnsupportedDocumentError(f"No se pudo abrir el PDF '{path.name}': {exc}") from exc
    try:
        scale = dpi / 72.0
        images: list[Image.Image] = []
        for index in range(len(pdf)):
            bitmap = pdf[index].render(scale=scale)
            images.append(bitmap.to_pil().convert("RGB"))
        return images
    finally:
        pdf.close()


def document_to_images(path: Path, dpi: int = 200) -> list[Image.Image]:
    """Return the pages of a PDF or the single image of an image file."""

    suffix = path.suffix.lower()
    if suffix in PDF_SUFFIXES:
        return render_pdf_pages(path, dpi=dpi)
    if suffix in IMAGE_SUFFIXES:
        return [load_image(path)]
    raise UnsupportedDocumentError(f"Formato no soportado: '{suffix}'.")
