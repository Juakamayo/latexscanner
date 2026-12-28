"""Scanned forms, letters and invoices keep their shape and their doubts."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("rapidocr")

from latexscanner.engines.ocr import OcrEngine
from latexscanner.ir.schema import Block, BlockType, Document
from latexscanner.latex import EmitResult, OutputMode, emit
from scan_samples import PRINTED, form, invoice, letter, scan, words


def _convert(
    source: Path, out: Path, mode: OutputMode = OutputMode.HYBRID
) -> tuple[Document, EmitResult, str]:
    document = OcrEngine().parse(source, assets_dir=out / "assets")
    result = emit(document, out, mode)
    return document, result, result.tex_path.read_text(encoding="utf-8")


def _blocks(document: Document, kind: BlockType) -> list[Block]:
    return [block for block in document.pages[0].blocks if block.type is kind]


@pytest.fixture(scope="module")
def form_scan(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return scan(form, tmp_path_factory.mktemp("form") / "form.pdf", angle=1.2)


def test_form_keeps_table_signatures_and_running_foot(form_scan: Path, tmp_path: Path) -> None:
    document, result, tex = _convert(form_scan, tmp_path)

    (table,) = _blocks(document, BlockType.TABLE)
    grid = table.data["grid"]
    assert len(grid["columns"]) == 4
    assert len(table.data["rows"]) == 8
    assert table.data["rows"][0] == ["N°", "NOMBRE", "CÓDIGO", "FIRMA"]
    assert table.data["rows"][1][:3] == ["1", "Persona de Ejemplo", "AB-1042"]
    assert _blocks(document, BlockType.SECTION) == []

    # Empty rows are there to be filled in.
    assert tex.count(r"\hline") == 9
    assert r"\Large\bfseries REGISTRO DE VISITAS" in tex
    assert "Firma del encargado" in tex
    assert "Firma de la visita" in tex
    assert r"\fancyfoot[L]{\small Documento de prueba 2026}" in tex
    assert r"\fancyfoot[R]{\small Página \thepage\ de \pageref*{LastPage}}" in tex
    assert r"\maketitle" not in tex
    assert len(result.assets) == 4
    assert all(asset.is_file() for asset in result.assets)


@pytest.mark.parametrize("mode", [OutputMode.HYBRID, OutputMode.FAITHFUL])
def test_handwriting_is_an_image_never_text(
    form_scan: Path, tmp_path: Path, mode: OutputMode
) -> None:
    document, result, tex = _convert(form_scan, tmp_path, mode)
    cells = _blocks(document, BlockType.TABLE)[0].data["grid"]["cells"]
    written = [cell for cell in cells if "image" in cell]
    assert [(cell["row"], cell["col"]) for cell in written] == [(1, 3), (2, 1)]
    assert all(cell["text"] == "" for cell in written)
    printed = "\n".join(line for line in tex.splitlines() if not line.startswith("%"))
    for cell in written:
        assert cell["image"] in printed
        if cell.get("guess"):
            assert cell["guess"] not in printed
    if mode is OutputMode.HYBRID:
        assert any("manuscritos" in warning for warning in result.warnings)


def test_letter_has_no_invented_headings(tmp_path: Path) -> None:
    source = scan(letter, tmp_path / "letter.pdf", angle=-0.6)
    document, _, tex = _convert(source, tmp_path / "out")
    assert _blocks(document, BlockType.SECTION) == []
    assert _blocks(document, BlockType.TITLE) == []
    assert _blocks(document, BlockType.TABLE) == []
    assert r"{\raggedleft Valle Claro, 3 de marzo de 2026\par}" in tex
    # The address keeps its lines; the paragraphs are joined.
    address = "Señora Directora", "Biblioteca Municipal de Valle Claro", "Presente"
    assert " \\\\\n".join(address) in tex
    assert "durante los sábados de abril" in tex
    assert "Persona de Ejemplo" in tex
    assert "firma-p1-1.png" in tex


def test_photo_with_shadow_and_merged_cells(tmp_path: Path) -> None:
    source = scan(invoice, tmp_path / "invoice.pdf", shadow=True)
    document, result, tex = _convert(source, tmp_path / "out")
    assert [block.text for block in _blocks(document, BlockType.SECTION)] == [
        "Detalle de los artículos",
        "Condiciones de entrega",
    ]
    rows = _blocks(document, BlockType.TABLE)[0].data["rows"]
    assert rows[1] == ["Cuaderno de tapa dura", "12", "2.500", "30.000"]
    assert r"\multicolumn{3}{|R{" in tex
    assert r"{\textbf{Total general}}" in tex
    assert len(_blocks(document, BlockType.LIST_ITEM)) == 3
    assert result.warnings == []


def test_short_cells_follow_the_weight_of_their_column() -> None:
    from latexscanner.engines.scan_blocks import _agree_on_bold

    cells = [
        {"row": row, "col": 0, "text": text, "bold": bold}
        for row, (text, bold) in enumerate([("N°", True), ("1", True), ("2", False), ("3", True)])
    ]
    _agree_on_bold(cells)
    assert [cell["bold"] for cell in cells] == [True] * 4


@pytest.mark.parametrize(
    ("font", "size", "angle"),
    [("Helvetica", 9, 0.5), ("Helvetica-Bold", 9, 0.0), ("Times-Roman", 11, -0.7)],
)
def test_print_is_not_taken_for_handwriting(
    tmp_path: Path, font: str, size: float, angle: float
) -> None:
    import numpy as np

    from latexscanner.engines import page_layout as pl
    from latexscanner.engines.ocr import _get_engine, lines_from_result
    from latexscanner.preprocess.render import render_pdf_page

    source = scan(words(font, size), tmp_path / "words.pdf", angle=angle)
    page = pl.analyze(np.asarray(render_pdf_page(source, 0, dpi=200)), 200 / 72)
    lines = lines_from_result(_get_engine()(page.image), 1.0)
    assert len(lines) >= len(PRINTED) - 1
    wrong = [
        line.text
        for line in lines
        if pl.is_handwritten(
            line.text,
            line.score,
            pl.measure(page, (line.x0, line.y0, line.x1, line.y1), line.text),
            strict=True,
        )
    ]
    assert wrong == []


def test_doubts_point_to_the_handwriting_and_its_place(form_scan: Path, tmp_path: Path) -> None:
    _, result, tex = _convert(form_scan, tmp_path)
    written = [doubt for doubt in result.doubts if doubt.level == "handwriting"]
    assert len(written) == 2
    for doubt in written:
        assert tex[doubt.start : doubt.end] == doubt.text
        assert doubt.text.startswith(r"\manuscrito{")
        assert doubt.page == 1
    # First row, last column, of a page that was scanned crooked.
    assert written[0].box is not None
    x0, y0, x1, y1 = written[0].box
    assert 0.70 < x0 < x1 < 0.86
    assert 0.16 < y0 < y1 < 0.22
    assert not [doubt for doubt in result.doubts if doubt.level == "error"]
