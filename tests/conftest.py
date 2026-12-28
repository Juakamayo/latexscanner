from __future__ import annotations

import os
from pathlib import Path

import pytest
import reportlab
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
        Path("/usr/share/fonts/liberation")
        / ("LiberationSans-Bold.ttf" if bold else "LiberationSans-Regular.ttf"),
        # Bundled with ReportLab: Pillow's default font has no accented glyphs.
        Path(reportlab.__file__).parent / "fonts" / ("VeraBd.ttf" if bold else "Vera.ttf"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return ImageFont.truetype(str(candidate), size)
    return ImageFont.load_default(size=size)


@pytest.fixture
def rich_pdf(tmp_path: Path) -> Path:
    """Digital PDF with title, section, paragraph, ruled table, figure, caption, formula."""

    figure_path = tmp_path / "figure.png"
    figure = Image.new("RGB", (400, 200), "steelblue")
    draw = ImageDraw.Draw(figure)
    draw.rectangle([20, 20, 180, 180], fill="orange")
    draw.ellipse([220, 60, 340, 180], fill="green")
    figure.save(figure_path)

    path = tmp_path / "rich.pdf"
    pdf = canvas.Canvas(str(path), pagesize=(595, 842))

    pdf.setFont("Helvetica-Bold", 20)
    pdf.drawString(72, 760, "Informe Trimestral")
    pdf.setFont("Helvetica", 11)
    for offset, line in enumerate(
        (
            "Este es un resumen del periodo con una tabla y una figura.",
            "Los datos se presentan de forma ordenada para facilitar la lectura.",
            "El objetivo es comprobar el emisor hibrido completo.",
        )
    ):
        pdf.drawString(72, 720 - offset * 14, line)

    pdf.setFont("Helvetica-Bold", 15)
    pdf.drawString(72, 660, "Resultados")

    pdf.setLineWidth(0.5)
    columns = [72, 250, 380, 500]
    rows_y = [632, 608, 584, 560, 536]
    for x in columns:
        pdf.line(x, rows_y[-1], x, rows_y[0])
    for y in rows_y:
        pdf.line(columns[0], y, columns[-1], y)
    pdf.setFont("Helvetica", 11)
    table_rows = (
        ("Producto", "Unidades", "Precio"),
        ("Manzanas", "120", "2,50"),
        ("Peras", "80", "3,10"),
        ("Total", "200", "5,60"),
    )
    for row_index, row in enumerate(table_rows):
        baseline = 615 - row_index * 24
        for x, cell in zip(columns, row, strict=False):
            pdf.drawString(x + 6, baseline, cell)

    pdf.drawImage(str(figure_path), 157.6, 330, width=280, height=140)
    pdf.setFont("Helvetica", 11)
    pdf.drawString(72, 300, "Figura 1: Resultados de ventas.")
    pdf.setFont("Helvetica", 12)
    pdf.drawCentredString(297.5, 260, "E = mc^2")

    pdf.showPage()
    pdf.save()
    return path


@pytest.fixture
def two_column_pdf(tmp_path: Path) -> Path:
    """Digital two-column article with a full-width title."""

    path = tmp_path / "two_columns.pdf"
    pdf = canvas.Canvas(str(path), pagesize=(595, 842))
    pdf.setFont("Helvetica-Bold", 20)
    pdf.drawCentredString(297.5, 780, "Articulo en dos columnas")

    for x, heading, lines in (
        (
            60,
            "Izquierda",
            (
                "Esta es la primera columna del documento con",
                "varias lineas que deben leerse antes que la",
                "columna derecha completa.",
            ),
        ),
        (
            330,
            "Derecha",
            (
                "Esta es la segunda columna del documento con",
                "varias lineas que deben leerse despues de",
                "terminar toda la columna izquierda.",
            ),
        ),
    ):
        pdf.setFont("Helvetica-Bold", 14)
        pdf.drawString(x, 720, heading)
        pdf.setFont("Helvetica", 11)
        for offset, line in enumerate(lines):
            pdf.drawString(x, 690 - offset * 14, line)

    pdf.showPage()
    pdf.save()
    return path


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
