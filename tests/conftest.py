from __future__ import annotations

from pathlib import Path

import pytest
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
