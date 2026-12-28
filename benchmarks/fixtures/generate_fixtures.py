"""Deterministic generator for the synthetic benchmark fixtures.

Every fixture is drawn and its ground truth recorded by the same call, so the
two cannot drift apart. The content is invented (CC0-1.0): no real documents.

Usage (from the repository root)::

    uv run python benchmarks/fixtures/generate_fixtures.py [--output DIR]

The same generator version, seed and locked dependencies produce identical
bytes: PDFs are written in ReportLab's invariant mode (no dates or random IDs)
and only use fonts bundled with ReportLab. Bump ``FIXTURE_SET_VERSION`` whenever
any fixture or ground truth changes.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import io
import json
import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import reportlab
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

FIXTURE_SET_VERSION = "1.0.0"
GENERATOR_VERSION = "1.0.0"
CREATED_DATE = "2026-12-27"
LICENSE = "CC0-1.0"
SEED = 20261226

PAGE_WIDTH, PAGE_HEIGHT = 595, 842
MARGIN = 72
SCAN_DPI = 150

_FONT_DIR = Path(reportlab.__file__).parent / "fonts"


@dataclass(frozen=True)
class Cell:
    text: str
    colspan: int = 1


type TableRow = Sequence[str | Cell]


@dataclass
class Recorder:
    """Collects ground-truth blocks page by page, in reading order."""

    pages: list[list[dict[str, Any]]] = field(default_factory=lambda: [[]])

    def add(self, block_type: str, **content: Any) -> None:
        self.pages[-1].append({"type": block_type, **content})

    def new_page(self) -> None:
        self.pages.append([])


def _as_cells(row: TableRow) -> list[Cell]:
    return [cell if isinstance(cell, Cell) else Cell(cell) for cell in row]


def _table_truth(rows: Sequence[TableRow]) -> dict[str, Any]:
    """HTML (with spans) plus a rectangular grid where covered cells are empty."""

    markup: list[str] = []
    grid: list[list[str]] = []
    for row in rows:
        cells = _as_cells(row)
        markup.append(
            "<tr>"
            + "".join(
                (f'<td colspan="{cell.colspan}">' if cell.colspan > 1 else "<td>")
                + html.escape(cell.text, quote=False)
                + "</td>"
                for cell in cells
            )
            + "</tr>"
        )
        grid.append([text for cell in cells for text in (cell.text, *[""] * (cell.colspan - 1))])
    return {"html": f"<table>{''.join(markup)}</table>", "rows": grid}


class DigitalSheet:
    """Born-digital PDF writer (real text layer, standard Helvetica)."""

    def __init__(self) -> None:
        self.truth = Recorder()
        self._buffer = io.BytesIO()
        self._pdf = canvas.Canvas(
            self._buffer, pagesize=(PAGE_WIDTH, PAGE_HEIGHT), invariant=1, pageCompression=0
        )
        self._y = 760.0

    def _line(self, text: str, *, x: float = MARGIN, size: float = 11, bold: bool = False) -> None:
        self._pdf.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        self._pdf.drawString(x, self._y, text)

    def furniture(self, header: str, page_number: int) -> None:
        """Running header and page number: excluded from the ground truth."""

        self._pdf.setFont("Helvetica", 8)
        self._pdf.drawString(MARGIN, 816, header)
        self._pdf.drawCentredString(PAGE_WIDTH / 2, 24, str(page_number))

    def title(self, text: str) -> None:
        self._line(text, size=22, bold=True)
        self._y -= 40
        self.truth.add("title", text=text)

    def section(self, text: str) -> None:
        self._y -= 8
        self._line(text, size=15, bold=True)
        self._y -= 26
        self.truth.add("section", text=text)

    def paragraph(self, *lines: str) -> None:
        for line in lines:
            self._line(line)
            self._y -= 14
        self._y -= 12
        self.truth.add("paragraph", text=" ".join(lines))

    def items(self, *items: str) -> None:
        for item in items:
            text = f"- {item}"
            self._line(text, x=MARGIN + 18)
            self._y -= 18
            self.truth.add("list_item", text=text)
        self._y -= 8

    def caption(self, text: str) -> None:
        self._line(text, size=10)
        self._y -= 30
        self.truth.add("caption", text=text)

    def formula(self, parts: Sequence[str | tuple[str]], latex: str) -> None:
        """Centered formula; one-element tuples are drawn as superscripts."""

        size, small = 13.0, 8.0
        runs = [(p, False) if isinstance(p, str) else (p[0], True) for p in parts]
        width = sum(
            self._pdf.stringWidth(text, "Helvetica", small if raised else size)
            for text, raised in runs
        )
        x = (PAGE_WIDTH - width) / 2
        for text, raised in runs:
            font_size = small if raised else size
            self._pdf.setFont("Helvetica", font_size)
            self._pdf.drawString(x, self._y + (5 if raised else 0), text)
            x += self._pdf.stringWidth(text, "Helvetica", font_size)
        self._y -= 34
        self.truth.add("formula", text="".join(text for text, _ in runs), latex=latex)

    def table(self, rows: Sequence[TableRow], widths: Sequence[float]) -> None:
        height = 22.0
        top = self._y + 14
        edges = [float(MARGIN)]
        for width in widths:
            edges.append(edges[-1] + width)
        self._pdf.setLineWidth(0.5)
        for index in range(len(rows) + 1):
            self._pdf.line(edges[0], top - index * height, edges[-1], top - index * height)
        for index, row in enumerate(rows):
            row_top = top - index * height
            self._pdf.line(edges[0], row_top, edges[0], row_top - height)
            column = 0
            self._pdf.setFont("Helvetica", 11)
            for cell in _as_cells(row):
                self._pdf.drawString(edges[column] + 6, row_top - 15, cell.text)
                column += cell.colspan
                self._pdf.line(edges[column], row_top, edges[column], row_top - height)
        self._y = top - len(rows) * height - 18
        self.truth.add("table", **_table_truth(rows))

    def new_page(self) -> None:
        self._pdf.showPage()
        self._y = 760.0
        self.truth.new_page()

    def save(self) -> bytes:
        self._pdf.showPage()
        self._pdf.save()
        return self._buffer.getvalue()


class ScannedSheet:
    """Single degraded raster page wrapped in a PDF without a text layer."""

    def __init__(self) -> None:
        self.truth = Recorder()
        self._scale = SCAN_DPI / 72
        size = (round(PAGE_WIDTH * self._scale), round(PAGE_HEIGHT * self._scale))
        self._image = Image.new("L", size, 255)
        self._draw = ImageDraw.Draw(self._image)
        self._y = 72.0

    def _line(self, text: str, *, x: float = MARGIN, size: float = 11, bold: bool = False) -> None:
        font = ImageFont.truetype(
            str(_FONT_DIR / ("VeraBd.ttf" if bold else "Vera.ttf")),
            round(size * self._scale),
            layout_engine=ImageFont.Layout.BASIC,
        )
        self._draw.text((x * self._scale, self._y * self._scale), text, font=font, fill=20)

    def title(self, text: str) -> None:
        self._line(text, size=20, bold=True)
        self._y += 46
        self.truth.add("title", text=text)

    def section(self, text: str) -> None:
        self._y += 8
        self._line(text, size=15, bold=True)
        self._y += 32
        self.truth.add("section", text=text)

    def paragraph(self, *lines: str) -> None:
        for line in lines:
            self._line(line)
            self._y += 16
        self._y += 16
        self.truth.add("paragraph", text=" ".join(lines))

    def items(self, *items: str) -> None:
        for item in items:
            text = f"- {item}"
            self._line(text, x=MARGIN + 18)
            self._y += 24
            self.truth.add("list_item", text=text)
        self._y += 8

    def save(self, rng: random.Random, *, angle: float, blur: float, noise: float) -> bytes:
        image = self._image.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=255)
        image = image.filter(ImageFilter.GaussianBlur(blur))
        grain = Image.frombytes("L", image.size, rng.randbytes(image.width * image.height))
        image = Image.blend(image, grain, noise)
        jpeg = io.BytesIO()
        image.save(jpeg, "JPEG", quality=55)
        jpeg.seek(0)

        buffer = io.BytesIO()
        pdf = canvas.Canvas(
            buffer, pagesize=(PAGE_WIDTH, PAGE_HEIGHT), invariant=1, pageCompression=0
        )
        pdf.drawImage(ImageReader(jpeg), 0, 0, width=PAGE_WIDTH, height=PAGE_HEIGHT)
        pdf.showPage()
        pdf.save()
        return buffer.getvalue()


type Built = tuple[bytes, Recorder]


def digital_es(rng: random.Random) -> Built:
    del rng
    sheet = DigitalSheet()
    sheet.furniture("Cooperativa Valle Imaginario", 1)
    sheet.title("Memoria anual de actividades")
    sheet.paragraph(
        "La cooperativa reunió a sus socios en otoño para revisar el año.",
        "Durante la sesión se presentó la evolución de cada taller y se",
        "acordó ampliar el horario de atención al público.",
    )
    sheet.section("Acuerdos principales")
    sheet.items(
        "Renovar la señalización del edificio",
        "Añadir un turno de tarde en la biblioteca",
        "Publicar un boletín trimestral",
    )
    sheet.new_page()
    sheet.furniture("Cooperativa Valle Imaginario", 2)
    sheet.section("Presupuesto")
    sheet.paragraph(
        "El gasto creció un 12 % respecto al periodo anterior, sobre todo",
        "por la reparación de la cubierta y la compra de equipos.",
    )
    sheet.paragraph("Referencia interna: expediente #A_27 & anexo {B}.")
    return sheet.save(), sheet.truth


def digital_en(rng: random.Random) -> Built:
    del rng
    sheet = DigitalSheet()
    sheet.furniture("Fictional Harbour Trust", 1)
    sheet.title("Harbour maintenance report")
    sheet.paragraph(
        "This report describes the inspection of the northern pier and the",
        "repairs that were completed before the winter season. All the names",
        "and figures in this document are invented.",
    )
    sheet.section("Findings")
    sheet.items(
        "Two mooring rings were replaced",
        "The access ramp needs a new handrail",
    )
    sheet.new_page()
    sheet.furniture("Fictional Harbour Trust", 2)
    sheet.section("Next steps")
    sheet.paragraph(
        "The team will repeat the inspection in spring and compare the",
        "results with the measurements that are listed in this report.",
    )
    return sheet.save(), sheet.truth


def scanned_es(rng: random.Random) -> Built:
    sheet = ScannedSheet()
    sheet.title("Acta de la reunión")
    sheet.paragraph(
        "La comisión se reunió por la mañana para revisar el plan de",
        "otoño. Asistieron nueve personas y se aprobó el calendario",
        "sin cambios.",
    )
    sheet.section("Temas tratados")
    sheet.items("Limpieza del jardín común", "Compra de sillas para el salón")
    sheet.paragraph("La próxima sesión será el 14 de marzo a las 18:30.")
    return sheet.save(rng, angle=0.4, blur=0.6, noise=0.08), sheet.truth


def scanned_en(rng: random.Random) -> Built:
    sheet = ScannedSheet()
    sheet.title("Workshop notes")
    sheet.paragraph(
        "The group tested three wooden frames and recorded the load",
        "that each one could hold. The second frame gave the best",
        "result with a load of 145 kg.",
    )
    sheet.section("Materials")
    sheet.items("Pine boards and steel screws", "Water based varnish")
    return sheet.save(rng, angle=-0.7, blur=0.8, noise=0.12), sheet.truth


def table_es(rng: random.Random) -> Built:
    del rng
    sheet = DigitalSheet()
    sheet.title("Inventario del almacén")
    sheet.paragraph("La tabla resume las existencias de la última revisión.")
    sheet.table(
        (
            ("Artículo", "Unidades", "Precio"),
            ("Cuaderno", "120", "2,50"),
            ("Lápiz", "340", "0,80"),
            ("Carpeta", "75", "3,10"),
        ),
        (180, 110, 110),
    )
    sheet.caption("Tabla 1: Existencias por artículo.")
    return sheet.save(), sheet.truth


def table_en(rng: random.Random) -> Built:
    del rng
    sheet = DigitalSheet()
    sheet.title("Visitors by season")
    sheet.paragraph("The table groups the visitors of each season by type of ticket.")
    sheet.table(
        (
            ("Season", Cell("Visitors", colspan=2)),
            ("", "Adults", "Children"),
            ("Spring", "410", "265"),
            ("Summer", "980", "720"),
        ),
        (150, 120, 120),
    )
    sheet.caption("Table 1: Visitors by season and ticket.")
    return sheet.save(), sheet.truth


def formula_en(rng: random.Random) -> Built:
    del rng
    sheet = DigitalSheet()
    sheet.title("Two classic equations")
    sheet.paragraph("The energy of a body at rest is given by the following equation.")
    sheet.formula(("E = mc", ("2",)), "E = mc^{2}")
    sheet.paragraph("The sides of a right triangle satisfy a second equation.")
    sheet.formula(("a", ("2",), " + b", ("2",), " = c", ("2",)), "a^{2} + b^{2} = c^{2}")
    return sheet.save(), sheet.truth


def mixed_es(rng: random.Random) -> Built:
    del rng
    sheet = DigitalSheet()
    sheet.title("Ensayo de caída libre")
    sheet.paragraph(
        "Se midió el tiempo de caída de una esfera desde varias alturas",
        "para comprobar la relación entre la altura y el tiempo.",
    )
    sheet.formula(("h = v t + k t", ("2",)), "h = v t + k t^{2}")
    sheet.section("Medidas")
    sheet.table(
        (("Altura (m)", "Tiempo (s)"), ("1,0", "0,45"), ("2,0", "0,64")),
        (150, 150),
    )
    sheet.caption("Tabla 1: Tiempos medidos en el ensayo.")
    sheet.items("La esfera pesa 50 g", "Cada medida se repitió tres veces")
    return sheet.save(), sheet.truth


@dataclass(frozen=True)
class Spec:
    id: str
    title: str
    language: str
    kind: str
    build: Callable[[random.Random], Built]
    notes: str


SPECS = (
    Spec("digital-es-01", "Memoria multipágina", "es", "digital", digital_es, "Dos páginas."),
    Spec("digital-en-01", "Informe multipágina", "en", "digital", digital_en, "Dos páginas."),
    Spec("scanned-es-01", "Acta escaneada", "es", "scanned", scanned_es, "Degradación leve."),
    Spec("scanned-en-01", "Notas escaneadas", "en", "scanned", scanned_en, "Degradación media."),
    Spec("table-es-01", "Tabla regular", "es", "table", table_es, "Rejilla 4x3."),
    Spec("table-en-01", "Tabla con celda combinada", "en", "table", table_en, "Un colspan."),
    Spec("formula-en-01", "Dos fórmulas", "en", "formula", formula_en, "Con superíndices."),
    Spec("mixed-es-01", "Texto, fórmula y tabla", "es", "mixed", mixed_es, "Una página."),
)


def _json_bytes(payload: Any) -> bytes:
    return (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _write(root: Path, relative: str, content: bytes) -> str:
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return hashlib.sha256(content).hexdigest()


def generate(root: Path) -> None:
    """Write sources, ground truth and ``manifest.json`` under ``root``."""

    entries: list[dict[str, Any]] = []
    for spec in SPECS:
        content, truth = spec.build(random.Random(f"{SEED}:{spec.id}"))
        source_path = f"files/{spec.id}.pdf"
        truth_path = f"ground-truth/{spec.id}.json"
        truth_payload = {
            "fixture_id": spec.id,
            "schema_version": "1.0",
            "pages": [
                {"page": number, "blocks": blocks}
                for number, blocks in enumerate(truth.pages, start=1)
            ],
        }
        entries.append(
            {
                "id": spec.id,
                "title": spec.title,
                "language": spec.language,
                "kind": spec.kind,
                "source_path": source_path,
                "source_size_bytes": len(content),
                "source_sha256": _write(root, source_path, content),
                "page_count": len(truth.pages),
                "ground_truth_path": truth_path,
                "ground_truth_sha256": _write(root, truth_path, _json_bytes(truth_payload)),
                "notes": spec.notes,
            }
        )
    manifest = {
        "fixture_set_version": FIXTURE_SET_VERSION,
        "license": LICENSE,
        "created_date": CREATED_DATE,
        "generator": "benchmarks/fixtures/generate_fixtures.py",
        "generator_version": GENERATOR_VERSION,
        "seed": SEED,
        "fixtures": entries,
    }
    _write(root, "manifest.json", _json_bytes(manifest))


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the synthetic benchmark fixtures.")
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent)
    generate(parser.parse_args().output)


if __name__ == "__main__":
    main()
