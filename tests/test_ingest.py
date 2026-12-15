from __future__ import annotations

from pathlib import Path

import pytest

from latexscanner.ingest import extract
from latexscanner.ingest.pdf import UnsupportedDocumentError
from latexscanner.ir.schema import BlockType


def test_extracts_all_pages(sample_pdf: Path) -> None:
    document = extract(sample_pdf)
    assert document.page_count == 2
    assert document.is_digital is True
    assert document.block_count > 0


def test_detects_title(sample_pdf: Path) -> None:
    document = extract(sample_pdf)
    titles = [block for block in document.pages[0].blocks if block.type is BlockType.TITLE]
    assert titles, "expected the large heading to be classified as a title"
    assert "Informe de Prueba" in titles[0].text


def test_detects_section_on_second_page(sample_pdf: Path) -> None:
    document = extract(sample_pdf)
    sections = [block for block in document.pages[1].blocks if block.type is BlockType.SECTION]
    assert sections
    assert sections[0].text == "Resultados"


def test_merges_wrapped_lines_into_paragraph(sample_pdf: Path) -> None:
    document = extract(sample_pdf)
    paragraphs = [
        block.text for block in document.pages[0].blocks if block.type is BlockType.PARAGRAPH
    ]
    assert len(paragraphs) == 1
    assert "reconstruirse como un solo bloque" in paragraphs[0]


def test_ignores_placeholder_metadata(sample_pdf: Path) -> None:
    # reportlab writes "untitled"/"anonymous" by default; they must not leak into \title.
    document = extract(sample_pdf)
    assert document.metadata.title is None
    assert document.metadata.author is None


def test_detects_list_items(sample_pdf: Path) -> None:
    document = extract(sample_pdf)
    items = [block for block in document.pages[0].blocks if block.type is BlockType.LIST_ITEM]
    assert len(items) == 2
    assert items[0].text.startswith("-")


def test_keeps_special_characters(sample_pdf: Path) -> None:
    document = extract(sample_pdf)
    assert "50%" in document.text
    assert "#1_2" in document.text


def test_preserves_bbox(sample_pdf: Path) -> None:
    document = extract(sample_pdf)
    for page in document.pages:
        for block in page.blocks:
            assert block.bbox is not None
            assert block.bbox.width >= 0
            assert block.bbox.height >= 0


def test_detects_spanish(sample_pdf: Path) -> None:
    document = extract(sample_pdf)
    assert document.metadata.language == "spanish"


def test_rejects_scanned_pdf(tmp_path: Path) -> None:
    from reportlab.pdfgen import canvas

    path = tmp_path / "blank.pdf"
    pdf = canvas.Canvas(str(path), pagesize=(595, 842))
    pdf.showPage()
    pdf.save()

    with pytest.raises(UnsupportedDocumentError):
        extract(path)
