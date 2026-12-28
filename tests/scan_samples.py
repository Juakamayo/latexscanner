"""Synthetic scans with invented data: forms, letters and invoices."""

from __future__ import annotations

import random
from collections.abc import Callable
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas

from latexscanner.preprocess.render import render_pdf_page

WIDTH, HEIGHT = A4


def _scribble(pdf: Canvas, x: float, y: float, width: float, height: float, seed: int) -> None:
    """A continuous pen stroke, like a signature or a quickly written name."""

    rng = random.Random(seed)
    path = pdf.beginPath()
    path.moveTo(x, y)
    steps = max(4, int(width / 7))
    for step in range(steps):
        x0, x1 = x + width * step / steps, x + width * (step + 1) / steps
        up = height * rng.uniform(0.3, 1.0)
        path.curveTo(x0, y + up, x1 + 3, y + up * 0.8, x1, y + rng.uniform(-0.2, 0.2) * height)
    pdf.setLineWidth(0.9)
    pdf.drawPath(path)


def form(pdf: Canvas) -> None:
    pdf.setFont("Helvetica-Bold", 16)
    pdf.drawCentredString(WIDTH / 2, 780, "REGISTRO DE VISITAS")
    pdf.setFont("Helvetica", 10)
    pdf.drawCentredString(WIDTH / 2, 760, 'Taller de prueba "Los Álamos", primera jornada')
    pdf.setLineWidth(1)
    pdf.line(60, 748, WIDTH - 60, 748)
    xs, top, row = [60, 100, 300, 420, WIDTH - 60], 720, 24
    for i in range(9):
        pdf.line(xs[0], top - i * row, xs[-1], top - i * row)
    for x in xs:
        pdf.line(x, top, x, top - 8 * row)
    pdf.setFont("Helvetica-Bold", 9)
    for x0, x1, text in zip(xs, xs[1:], ["N°", "NOMBRE", "CÓDIGO", "FIRMA"], strict=False):
        pdf.drawCentredString((x0 + x1) / 2, top - 15, text)
    pdf.setFont("Helvetica", 9)
    for i in range(1, 8):
        pdf.drawCentredString(80, top - i * row - 15, str(i))
    pdf.drawString(106, top - row - 15, "Persona de Ejemplo")
    pdf.drawString(306, top - row - 15, "AB-1042")
    _scribble(pdf, 430, top - 2 * row + 6, 70, 13, 1)
    _scribble(pdf, 110, top - 3 * row + 6, 120, 13, 2)
    for x, label, seed in ((80, "Firma del encargado", 3), (340, "Firma de la visita", 4)):
        pdf.setLineWidth(0.8)
        pdf.line(x, 400, x + 170, 400)
        pdf.drawCentredString(x + 85, 388, label)
        _scribble(pdf, x + 30, 405, 100, 40, seed)
    pdf.setFont("Helvetica", 8)
    pdf.drawString(60, 34, "Documento de prueba 2026")
    pdf.drawRightString(WIDTH - 60, 34, "Página 1 de 1")


def letter(pdf: Canvas) -> None:
    pdf.setFont("Times-Roman", 11)
    pdf.drawRightString(WIDTH - 72, 770, "Valle Claro, 3 de marzo de 2026")
    y = 730
    for line in ("Señora Directora", "Biblioteca Municipal de Valle Claro", "Presente"):
        pdf.drawString(72, y, line)
        y -= 15
    y -= 15
    paragraphs = [
        "De mi consideración: por medio de esta carta solicito el uso de la sala de lectura "
        "durante los sábados de abril, con el fin de realizar un taller abierto a la comunidad "
        "sobre encuadernación y cuidado de libros antiguos.",
        "El taller tendrá cuatro sesiones de dos horas. Los materiales serán aportados por "
        "quienes participen, de modo que la biblioteca no tendrá ningún costo asociado a la "
        "actividad.",
        "Agradezco de antemano su respuesta y quedo a su disposición para cualquier consulta.",
    ]
    for paragraph in paragraphs:
        line = ""
        for word in paragraph.split():
            if pdf.stringWidth(f"{line} {word}", "Times-Roman", 11) > WIDTH - 144:
                pdf.drawString(72, y, line)
                y, line = y - 15, word
            else:
                line = f"{line} {word}".strip()
        pdf.drawString(72, y, line)
        y -= 25
    pdf.drawString(72, y, "Atentamente,")
    _scribble(pdf, 240, y - 75, 110, 38, 7)
    pdf.setLineWidth(0.8)
    pdf.line(210, y - 80, 390, y - 80)
    pdf.drawCentredString(300, y - 93, "Persona de Ejemplo")


def invoice(pdf: Canvas) -> None:
    pdf.setFont("Helvetica-Bold", 15)
    pdf.drawString(60, 780, "Orden de compra 118")
    pdf.setFont("Helvetica", 10)
    pdf.drawString(60, 758, "Entregar los artículos en la bodega norte antes del día indicado.")
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(60, 728, "Detalle de los artículos")
    xs, top, row = [60, 280, 360, 440, WIDTH - 60], 710, 22
    for i in range(6):
        pdf.line(xs[0], top - i * row, xs[-1], top - i * row)
    for index, x in enumerate(xs):
        pdf.line(x, top, x, top - (4 if index in (1, 2) else 5) * row)
    rows = [
        ("Artículo", "Cantidad", "Precio", "Total"),
        ("Cuaderno de tapa dura", "12", "2.500", "30.000"),
        ("Caja de lápices", "5", "4.200", "21.000"),
        ("Resma de papel", "3", "5.100", "15.300"),
    ]
    for r, values in enumerate(rows):
        pdf.setFont("Helvetica-Bold" if r == 0 else "Helvetica", 9)
        pdf.drawString(66, top - r * row - 14, values[0])
        for c in range(1, 4):
            pdf.drawRightString(xs[c + 1] - 6, top - r * row - 14, values[c])
    pdf.setFont("Helvetica-Bold", 9)
    pdf.drawRightString(434, top - 4 * row - 14, "Total general")
    pdf.drawRightString(xs[-1] - 6, top - 4 * row - 14, "66.300")
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(60, 570, "Condiciones de entrega")
    pdf.setFont("Helvetica", 10)
    for i, text in enumerate(
        ("Entrega en horario de oficina.", "Pago a treinta días.", "Embalaje incluido.")
    ):
        pdf.drawString(66, 550 - 16 * i, f"{i + 1}. {text}")


PRINTED = (
    *("CÓDIGO", "RAZÓN SOCIAL", "DIRECCIÓN", "TELÉFONO", "AÑO", "QUILLOTA", "FECHA/HORA"),
    *("ÁREA (M2)", "CÉDULA", "12.345.678-9", "$ 1.250.000", "03/03/2026", "10:45", "100%"),
    *("(+56) 2 2345", "Dirección", "Página", "Jefe de área", "correo@ejemplo.cl", "Júpiter"),
)


def words(font: str, size: float) -> Callable[[Canvas], None]:
    """Short printed texts, with the signs that stand out of a line."""

    def draw(pdf: Canvas) -> None:
        pdf.setFont(font, size)
        for index, word in enumerate(PRINTED):
            pdf.drawString(70 + 240 * (index % 2), 780 - index // 2 * 48, word)

    return draw


def scan(
    draw: Callable[[Canvas], None],
    target: Path,
    *,
    angle: float = 0.0,
    shadow: bool = False,
) -> Path:
    """Draw a page and degrade it as a scanner, or a phone, would."""

    source = target.with_name(f"{target.stem}-digital.pdf")
    pdf = Canvas(str(source), pagesize=A4)
    draw(pdf)
    pdf.save()
    image = render_pdf_page(source, 0, dpi=200).convert("L")
    image = image.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=255)
    image = image.filter(ImageFilter.GaussianBlur(0.6))
    rng = np.random.default_rng(5)
    pixels = np.asarray(image, dtype=np.float32) + rng.normal(0, 6, (image.height, image.width))
    if shadow:
        pixels *= np.linspace(0.62, 1.0, image.width)[None, :]
    page = Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8))
    pen = ImageDraw.Draw(page)
    for _ in range(60):
        x, y = rng.integers(0, page.width), rng.integers(0, page.height)
        pen.point((int(x), int(y)), fill=60)
    page.convert("RGB").save(target, resolution=200.0)
    source.unlink()
    return target


__all__ = ["PRINTED", "form", "invoice", "letter", "scan", "words"]
