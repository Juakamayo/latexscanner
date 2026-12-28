"""Structure inferred from OCR lines; does not need RapidOCR installed."""

from __future__ import annotations

from latexscanner.engines.ocr import _build_blocks, _Line, group_lines
from latexscanner.ir.schema import Block, BlockType


def _line(text: str, y: float, *, advance: float, height: float = 17.0, x: float = 70) -> _Line:
    return _Line(text, 0.99, x, y, x + advance * len(text), y + height)


def _blocks(*lines: _Line, page_index: int = 0) -> list[Block]:
    return _build_blocks(group_lines(list(lines)), page_index, 842)


def test_headings_are_found_even_when_boxes_have_the_same_height() -> None:
    # Widths and heights measured with RapidOCR on benchmarks/fixtures scanned-es-01.
    blocks = _blocks(
        _line("Acta de la reunión", 70, advance=11.8, height=24.8),
        _line("La comisión se reunió por la mañana para revisar el plan", 115, advance=5.7),
        _line("otoño. Asistieron nueve personas y se aprobó el", 131, advance=5.7, height=17.6),
        _line("sin cambios.", 149, advance=5.9, height=12.2),
        _line("Temas tratados", 190, advance=9.6, height=16.9),
        _line("- Limpieza del jardín común", 222, advance=5.8, x=90),
        page_index=0,
    )
    assert [block.type for block in blocks] == [
        BlockType.TITLE,
        BlockType.PARAGRAPH,
        BlockType.SECTION,
        BlockType.LIST_ITEM,
    ]
    assert blocks[1].text.endswith("aprobó el sin cambios.")
    assert blocks[2].level == 1
    size = blocks[1].style.font_size
    assert size is not None and 10 <= size <= 13


def test_plain_text_noise_does_not_create_headings() -> None:
    blocks = _blocks(
        _line("Una primera frase de texto corriente en la página", 100, advance=5.5),
        _line("Total: 1.250,00", 200, advance=6.1),
        _line("12", 260, advance=9.0),
        _line("IMPORTE NETO", 320, advance=7.2),
    )
    assert {block.type for block in blocks} == {BlockType.PARAGRAPH}
