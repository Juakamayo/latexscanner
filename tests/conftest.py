from __future__ import annotations

import os
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont
from reportlab.pdfgen import canvas


@pytest.fixture
def sample_pdf(tmp_path: Path) -> Path:
    """A small, fully reproducible digital PDF used across tests."""

    path = tmp_path / "sample.pdf"
    pdf = canvas.Canvas(str(path), pagesize=(595, 842))

    pdf.setFont("Helvetica-Bold", 22)
    pdf.drawString(72, 760, "Informe de Prueba")

    pdf.setFont("Helvetica", 11)
    y = 720
    for line in (
        "Este es un parrafo de prueba para el escaner.",
        "Contiene varias lineas de texto normal",
        "que deben reconstruirse como un solo bloque.",
    ):
        pdf.drawString(72, y, line)
        y -= 14

    y -= 12
    for item in ("Primer elemento de la lista", "Segundo elemento de la lista"):
        pdf.drawString(90, y, "- " + item)
        y -= 16

    pdf.showPage()

    pdf.setFont("Helvetica-Bold", 16)
    pdf.drawString(72, 760, "Resultados")

    pdf.setFont("Helvetica", 11)
    pdf.drawString(72, 720, "Caracteres especiales: 50% & #1_2 {x} ~ ^ \\ fin.")

    pdf.showPage()
    pdf.save()
    return path


def _load_font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    windir = Path(os.environ.get("WINDIR", "C:/Windows"))
    candidates = [
        windir / "Fonts" / ("arialbd.ttf" if bold else "arial.ttf"),
        Path(
            "/usr/share/fonts/truetype/dejavu/"
            + ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")
        ),
        Path(
            "/usr/share/fonts/truetype/liberation/"
            + ("LiberationSans-Bold.ttf" if bold else "LiberationSans-Regular.ttf")
        ),
    ]
    for candidate in candidates:
        if candidate.exists():
            return ImageFont.truetype(str(candidate), size)
    return ImageFont.load_default(size=size)


def _render_text_image() -> Image.Image:
    """Synthetic 'scan' with a title, wrapped paragraph, list and accents."""

    image = Image.new("RGB", (1200, 460), "white")
    draw = ImageDraw.Draw(image)
    title = _load_font(36, bold=True)
    body = _load_font(24)

    draw.text((60, 36), "Factura de Servicios 2026", font=title, fill="black")
    draw.text((60, 120), "Cliente: Núñez & Asociados, S.L. — Año 2026", font=body, fill="black")
    draw.text(
        (60, 160),
        "Concepto: reparación de equipos; camión, árbol, español.",
        font=body,
        fill="black",
    )
    draw.text((60, 240), "Este es un parrafo de prueba para el escaner.", font=body, fill="black")
    draw.text((60, 272), "Contiene varias lineas de texto normal.", font=body, fill="black")
    draw.text((80, 350), "- Primer elemento de la lista", font=body, fill="black")
    draw.text((80, 390), "- Segundo elemento de la lista", font=body, fill="black")
    return image


@pytest.fixture
def text_image(tmp_path: Path) -> Path:
    path = tmp_path / "scan.png"
    _render_text_image().save(path)
    return path


@pytest.fixture
def scanned_pdf(tmp_path: Path) -> Path:
    """A one-page PDF with no text layer (an image wrapped in a PDF)."""

    path = tmp_path / "scanned.pdf"
    _render_text_image().convert("RGB").save(path, resolution=150.0)
    return path
