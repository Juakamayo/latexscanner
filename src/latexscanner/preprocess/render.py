"""Page rendering: PDF pages and image files -> RGB PIL images."""

from __future__ import annotations

from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image

from latexscanner.errors import UnsupportedDocumentError
from latexscanner.ir.schema import BBox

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


def render_pdf_page(path: Path, page_index: int, dpi: int = 110) -> Image.Image:
    """Render one PDF page (0-based) as an RGB image."""

    try:
        pdf = pdfium.PdfDocument(str(path))
    except Exception as exc:
        raise UnsupportedDocumentError(f"No se pudo abrir el PDF '{path.name}': {exc}") from exc
    try:
        if page_index < 0 or page_index >= len(pdf):
            raise UnsupportedDocumentError(f"Página fuera de rango: {page_index + 1}")
        bitmap = pdf[page_index].render(scale=dpi / 72.0)
        rendered: Image.Image = bitmap.to_pil().convert("RGB")
        return rendered
    finally:
        pdf.close()


def pdf_page_count(path: Path) -> int:
    """Return the number of pages in a PDF."""

    try:
        pdf = pdfium.PdfDocument(str(path))
    except Exception as exc:
        raise UnsupportedDocumentError(f"No se pudo abrir el PDF '{path.name}': {exc}") from exc
    try:
        return len(pdf)
    finally:
        pdf.close()


def render_pdf_crop(
    path: Path,
    page_index: int,
    bbox: BBox,
    *,
    dpi: int = 200,
    padding: float = 2.0,
) -> Image.Image:
    """Render a region of a PDF page (top-left point coordinates) as an image."""

    try:
        pdf = pdfium.PdfDocument(str(path))
    except Exception as exc:
        raise UnsupportedDocumentError(f"No se pudo abrir el PDF '{path.name}': {exc}") from exc
    try:
        if page_index < 0 or page_index >= len(pdf):
            raise UnsupportedDocumentError(f"Página fuera de rango: {page_index + 1}")
        page = pdf[page_index]
        page_width, page_height = page.get_size()
        left = max(0.0, bbox.x0 - padding)
        right = min(float(page_width), bbox.x1 + padding)
        top = max(0.0, bbox.y0 - padding)
        bottom = min(float(page_height), bbox.y1 + padding)
        if right <= left or bottom <= top:
            raise UnsupportedDocumentError("Región vacía para recortar.")
        # pypdfium2 takes (left, bottom, right, top) amounts to cut off the view.
        crop = (
            left,
            float(page_height) - bottom,
            float(page_width) - right,
            top,
        )
        scale = dpi / 72.0
        bitmap = page.render(scale=scale, crop=crop)
        rendered: Image.Image = bitmap.to_pil().convert("RGB")
        return rendered
    finally:
        pdf.close()


def crop_image_region(
    path: Path,
    bbox: BBox,
    *,
    page_width: float,
    page_height: float,
    padding: float = 2.0,
) -> Image.Image:
    """Crop a region (in page points) of an image file."""

    image = load_image(path)
    if page_width <= 0 or page_height <= 0:
        return image
    scale_x = image.width / page_width
    scale_y = image.height / page_height
    left = max(0, int((bbox.x0 - padding) * scale_x))
    top = max(0, int((bbox.y0 - padding) * scale_y))
    right = min(image.width, int((bbox.x1 + padding) * scale_x))
    bottom = min(image.height, int((bbox.y1 + padding) * scale_y))
    if right <= left or bottom <= top:
        raise UnsupportedDocumentError("Región vacía para recortar.")
    return image.crop((left, top, right, bottom))
