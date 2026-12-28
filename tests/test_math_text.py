from __future__ import annotations

from pathlib import Path

import pytest
from reportlab.pdfgen import canvas

from latexscanner.ingest import extract
from latexscanner.ingest.math_text import Glyph, formula_latex
from latexscanner.ir.schema import Block, BlockType, Document, Page
from latexscanner.latex.emitter import OutputMode, emit


def _glyphs(*runs: tuple[str, float], font: str = "Helvetica") -> list[Glyph]:
    """Lay out ``(text, rise)`` runs; raised or lowered runs use a smaller size."""

    glyphs: list[Glyph] = []
    x = 0.0
    for text, rise in runs:
        size = 7.0 if rise else 10.0
        bottom = 100 - rise + 0.2 * size
        for char in text:
            if char != " ":
                glyphs.append(Glyph(char, x, x + 5, bottom - size, bottom, size, font))
            x += 5
    return glyphs


@pytest.mark.parametrize(
    ("runs", "expected"),
    [
        ([("E = mc", 0), ("2", 4)], "E = mc^{2}"),
        ([("x", 0), ("1", -1.5), (" + y", 0), ("10", 4), (" = 3", 0)], "x_{1} + y^{10} = 3"),
        ([("a ≤ πr", 0), ("2", 4)], r"a \leq \pi r^{2}"),
        ([("rate = 3", 0)], r"\mathrm{rate} = 3"),
        ([("y = sin(x)", 0)], r"y = \sin (x)"),
        ([("y = -x", 0)], "y = -x"),
    ],
)
def test_simple_formulas(runs: list[tuple[str, float]], expected: str) -> None:
    assert formula_latex(_glyphs(*runs)) == expected


@pytest.mark.parametrize(
    "text", ["s =", "= 3", "∑ x = 3", "f(x = 2", "total cost = units", "x = ½", ""]
)
def test_uncertain_formulas_are_not_guessed(text: str) -> None:
    assert formula_latex(_glyphs((text, 0))) is None


def test_adjacent_math_italic_letters_are_a_product() -> None:
    assert formula_latex(_glyphs(("F = abc", 0), font="ABCDEF+CMMI10")) == "F = abc"


def _draw_words(pdf: canvas.Canvas, x: float, y: float, text: str, gap: float) -> None:
    """Position every word separately, as TeX does, without space characters."""

    for word in text.split():
        pdf.drawString(x, y, word)
        x += pdf.stringWidth(word, "Helvetica", 10) + gap


def test_words_without_space_characters_are_separated(tmp_path: Path) -> None:
    path = tmp_path / "tex-like.pdf"
    pdf = canvas.Canvas(str(path), pagesize=(595, 842))
    pdf.setFont("Helvetica", 10)
    _draw_words(pdf, 72, 700, "Una linea justificada con espacios estrechos", 2.2)
    _draw_words(pdf, 72, 688, "y otra linea con espacios mas anchos.", 4.5)
    pdf.drawCentredString(297, 640, "a = b")
    pdf.drawString(500, 640, "(2.1)")
    pdf.save()

    paragraph, formula = extract(path).pages[0].blocks
    assert paragraph.text == (
        "Una linea justificada con espacios estrechos y otra linea con espacios mas anchos."
    )
    assert formula.type is BlockType.FORMULA
    assert formula.data == {"latex": "a = b", "number": "2.1"}


def test_emitter_keeps_printed_numbers(tmp_path: Path) -> None:
    blocks = [
        Block(id="1", type=BlockType.SECTION, text="2.1 Datos", level=2),
        Block(id="2", type=BlockType.SECTION, text="Datos", level=2, reading_order=1),
        Block(
            id="3",
            type=BlockType.FORMULA,
            text="a = b",
            reading_order=2,
            data={"latex": "a = b", "number": "2.1"},
        ),
    ]
    document = Document(pages=[Page(index=0, width=595, height=842, blocks=blocks)])
    tex = emit(document, tmp_path, OutputMode.HYBRID).tex_path.read_text(encoding="utf-8")
    assert r"\subsection*{2.1 Datos}" in tex
    assert r"\subsection{Datos}" in tex
    assert r"a = b \tag{2.1}" in tex
