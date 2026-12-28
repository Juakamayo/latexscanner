"""Display formulas rebuilt from real TeX output (sources next to the PDFs)."""

from __future__ import annotations

from pathlib import Path

import pytest

from latexscanner.ingest import extract
from latexscanner.ingest.math_text import Glyph, Rule, decode_symbol, formula_latex
from latexscanner.ir.schema import Block, BlockType

DATA = Path(__file__).parent / "data"


def _formulas(name: str) -> list[Block]:
    return [b for b in extract(DATA / name).pages[0].blocks if b.type is BlockType.FORMULA]


@pytest.mark.parametrize("name", ["formulas-xetex.pdf", "formulas-pdftex.pdf"])
def test_fractions_roots_and_limits(name: str) -> None:
    formulas = _formulas(name)
    assert [block.data.get("latex") for block in formulas] == [
        r"s = \frac{a + b}{2}",
        r"\sum_{i=1}^{n}i = \frac{n(n + 1)}{2}",
        r"x = \frac{-b \pm \sqrt{b^{2} - 4ac}}{2a}",
        r"\int_{0}^{1} x^{2} dx = \frac{1}{3}",
        r"f(x) = \frac{1}{1 + \frac{1}{x}}",
        r"\prod_{k=1}^{n} \frac{a_{k}}{b_{k}} + \sqrt{x + 1}",
        r"e^{x} = \lim_{n\to \infty} \left(1 + \frac{x}{n}\right)^{n}",
    ]
    assert [block.data.get("number") for block in formulas] == list("1234567")


def test_only_formulas_understood_as_a_whole_are_converted() -> None:
    # The source also has a matrix, cases, inline math, underlines and two tables.
    formulas = _formulas("formulas-hard.pdf")
    assert [b.data["latex"] for b in formulas if "latex" in b.data] == [
        r"\sum_{i=1}^{n}\sum_{j=1}^{m}a_{ij}x_{i}^{2} = \int_{-\infty}^{\infty} e^{-x^{2}} dx",
        r"y = \sqrt[3]{x + 1}",
        r"a = \frac{b}{c} + 1",
        r"d = \frac{e}{f} - 2",
        r"\bar{x} = \frac{1}{n} \sum_{i=1}^{n}x_{i},",
        r"\sigma^{2} = \frac{\sum_{i=1}^{n}(x_{i} - \mu )^{2}}{n - 1}",
        r"\sin^{2} \theta + \cos^{2} \theta = 1",
    ]


def _glyph(text: str, x: float, base: float) -> Glyph:
    return Glyph(text, x, x + 5, base - 8, base + 2, 10, "CMMI10", baseline=base)


def test_a_table_line_is_not_a_fraction_bar() -> None:
    cells = [_glyph("x", 100, 92), _glyph("y", 100, 108)]
    assert formula_latex(cells, [Rule(99.5, 105.5, 97)]) == r"\frac{x}{y}"
    assert formula_latex(cells, [Rule(94, 111, 97)]) is None


def test_symbol_codes_are_decoded_only_for_tex_extension_fonts() -> None:
    assert decode_symbol("(cid:88)", "ABCDEF+CMEX10") == "\u2211"
    assert decode_symbol("(cid:88)", "ABCDEF+Arial") == "(cid:88)"
