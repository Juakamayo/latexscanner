"""Inline formulas and page furniture (TeX sources next to the PDFs)."""

from __future__ import annotations

from pathlib import Path

import pytest

from latexscanner.ingest import extract
from latexscanner.ingest.furniture import mark_page_furniture
from latexscanner.ir.schema import BBox, Block, BlockType, Page
from latexscanner.latex.emitter import OutputMode, emit

DATA = Path(__file__).parent / "data"


@pytest.mark.parametrize("name", ["inline-pdftex.pdf", "inline-xetex.pdf"])
def test_inline_formulas_are_separated_from_the_text(name: str, tmp_path: Path) -> None:
    document = extract(DATA / name)
    tex = emit(document, tmp_path, OutputMode.HYBRID).tex_path.read_text(encoding="utf-8")
    for expected in (
        r"Let $f(x) = ax^{2} + bx + c$ be a function (with $a \neq 0$), and let",
        r"x_{2} = -\frac{b}{a}$ holds in 2020 cases, see page 3.",
        r"For every $\epsilon > 0$ there is $\delta$ such that $|x - y| < \delta$ implies",
        r"The $n$-th term is $a_{n+1}^{2}$, and $\sum_{i=1}^{n} x_{i}$ converges when",
        r"as is well known.\textsuperscript{1}",
        r"Water (H\textsubscript{2}O) boils at 100 degrees, 50\% of the time \& more, a plain",
        r"\item First point with $\alpha$ and $\beta$.",
        r"\textsuperscript{1}A note with $y$ inside.",
    ):
        assert expected in tex
    assert "equation" not in tex
    numbers = [b.text for p in document.pages for b in p.blocks if b.type is BlockType.PAGE_NUMBER]
    assert numbers == ["1", "2"]


def _page(index: int, *texts: tuple[str, float]) -> Page:
    blocks = [
        Block(
            id=str(order),
            type=BlockType.PARAGRAPH,
            text=text,
            bbox=BBox(x0=70, y0=y, x1=300, y1=y + 10),
            reading_order=order,
        )
        for order, (text, y) in enumerate(texts)
    ]
    return Page(index=index, width=595, height=842, blocks=blocks)


def test_running_heads_are_repeated_and_apart() -> None:
    pages = [
        _page(i, (f"Informe anual, hoja {i}", 60), ("Texto propio", 100), (f"- {i} -", 770))
        for i in range(1, 4)
    ]
    mark_page_furniture(pages)
    for page in pages:
        assert [block.type for block in page.blocks] == [
            BlockType.HEADER,
            BlockType.PARAGRAPH,
            BlockType.PAGE_NUMBER,
        ]


def test_content_near_the_edges_is_kept() -> None:
    pages = [
        _page(0, ("Un encabezado que aparece una sola vez", 60), ("Texto", 100)),
        _page(1, ("Total de la lista", 745), ("42", 757)),
    ]
    mark_page_furniture(pages)
    assert {block.type for page in pages for block in page.blocks} == {BlockType.PARAGRAPH}
