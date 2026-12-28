from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

pytest.importorskip("rapidocr")

from latexscanner.cli import app
from latexscanner.engines.ocr import OcrEngine
from latexscanner.ir.schema import BlockType, Document
from latexscanner.latex import OutputMode, emit


def _parse(path: Path) -> Document:
    return OcrEngine().parse(path)


def test_ocr_engine_metadata(text_image: Path) -> None:
    document = _parse(text_image)
    assert document.engine == "ocr"
    assert document.is_digital is False
    assert document.page_count == 1
    assert document.metadata.language == "spanish"
    assert document.metadata.title is not None
    assert "Factura" in document.metadata.title


def test_ocr_reads_accents_and_symbols(text_image: Path) -> None:
    text = _parse(text_image).text
    assert "Núñez" in text
    assert "Año" in text
    assert "español" in text


def test_ocr_infers_structure(text_image: Path) -> None:
    blocks = _parse(text_image).pages[0].blocks

    title = next(block for block in blocks if block.type is BlockType.TITLE)
    assert "Factura de Servicios 2026" in title.text

    items = [block for block in blocks if block.type is BlockType.LIST_ITEM]
    assert len(items) == 2

    paragraphs = [block for block in blocks if block.type is BlockType.PARAGRAPH]
    assert any(
        "parrafo de prueba" in block.text and "varias lineas" in block.text for block in paragraphs
    ), "wrapped lines should be merged into a single paragraph"


def test_ocr_bboxes_confidence_and_order(text_image: Path) -> None:
    page = _parse(text_image).pages[0]
    assert page.blocks
    for block in page.blocks:
        assert block.bbox is not None
        assert 0 <= block.bbox.x0 < block.bbox.x1 <= page.width + 1
        assert 0 <= block.bbox.y0 < block.bbox.y1 <= page.height + 1
        assert 0.5 < block.confidence <= 1.0
        assert block.source.value == "ocr"

    order = [block.reading_order for block in page.blocks]
    assert order == sorted(order)
    tops = [block.bbox.y0 for block in page.blocks if block.bbox is not None]
    assert tops == sorted(tops)


def test_ocr_on_scanned_pdf(scanned_pdf: Path) -> None:
    document = _parse(scanned_pdf)
    assert document.page_count == 1
    assert "Núñez" in document.text


def test_ocr_output_emits_tex(text_image: Path, tmp_path: Path) -> None:
    document = _parse(text_image)
    result = emit(document, tmp_path / "out", OutputMode.HYBRID)
    tex = result.tex_path.read_text(encoding="utf-8")
    assert r"\Large\bfseries Factura de Servicios 2026\par" in tex
    assert r"\begin{itemize}" in tex
    assert r"Núñez \& Asociados" in tex


def test_cli_converts_image_with_ocr(text_image: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    result = CliRunner().invoke(
        app, ["convert", str(text_image), "-o", str(out), "--engine", "ocr"]
    )
    assert result.exit_code == 0, result.stdout
    assert (out / "main.tex").is_file()
