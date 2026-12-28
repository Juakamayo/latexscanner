from __future__ import annotations

from pathlib import Path

import pytest
from reportlab.pdfgen import canvas

from latexscanner.ingest import extract
from latexscanner.ingest.pdf import UnsupportedDocumentError
from latexscanner.ir.schema import BlockType
from latexscanner.latex.emitter import emit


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


def test_rejects_scanned_pdf_with_digital_engine(tmp_path: Path) -> None:
    from reportlab.pdfgen import canvas

    from latexscanner.ingest.pdf import extract as extract_digital

    path = tmp_path / "blank.pdf"
    pdf = canvas.Canvas(str(path), pagesize=(595, 842))
    pdf.showPage()
    pdf.save()

    with pytest.raises(UnsupportedDocumentError):
        extract_digital(path)


def test_headings_levels_when_title_shares_page(tmp_path: Path) -> None:
    from reportlab.pdfgen import canvas

    path = tmp_path / "headings.pdf"
    pdf = canvas.Canvas(str(path), pagesize=(595, 842))
    pdf.setFont("Helvetica-Bold", 22)
    pdf.drawString(72, 760, "Manual de Uso")
    pdf.setFont("Helvetica-Bold", 16)
    pdf.drawString(72, 700, "Introduccion")
    pdf.setFont("Helvetica-Bold", 13)
    pdf.drawString(72, 660, "Detalle tecnico")
    pdf.setFont("Helvetica", 11)
    for offset, line in enumerate(
        (
            "Texto normal del cuerpo con suficiente longitud para superar el umbral digital.",
            "Segunda linea del mismo parrafo para que el extractor lo reconozca sin problemas.",
            "Tercera linea del mismo parrafo para que el extractor lo reconozca sin problemas.",
        )
    ):
        pdf.drawString(72, 620 - offset * 14, line)
    pdf.showPage()
    pdf.save()

    document = extract(path)
    blocks = document.pages[0].blocks
    title = next(block for block in blocks if block.type is BlockType.TITLE)
    sections = [block for block in blocks if block.type is BlockType.SECTION]
    assert title.text == "Manual de Uso"
    assert [(block.text, block.level) for block in sections] == [
        ("Introduccion", 1),
        ("Detalle tecnico", 2),
    ]


def test_rich_pdf_extracts_table_figure_caption_and_formula(rich_pdf: Path) -> None:
    document = extract(rich_pdf)
    blocks = document.pages[0].blocks

    table = next(block for block in blocks if block.type is BlockType.TABLE)
    assert table.data["rows"] == [
        ["Producto", "Unidades", "Precio"],
        ["Manzanas", "120", "2,50"],
        ["Peras", "80", "3,10"],
        ["Total", "200", "5,60"],
    ]
    assert table.text.startswith("Producto Unidades Precio")

    figure = next(block for block in blocks if block.type is BlockType.FIGURE)
    assert figure.bbox is not None
    assert figure.bbox.width > 200 and figure.bbox.height > 100

    caption = next(block for block in blocks if block.type is BlockType.CAPTION)
    assert caption.text == "Figura 1: Resultados de ventas."

    formula = next(block for block in blocks if block.type is BlockType.FORMULA)
    assert formula.text == "E = mc^2"

    types = [block.type for block in blocks]
    assert (
        types.index(BlockType.TABLE)
        < types.index(BlockType.FIGURE)
        < types.index(BlockType.CAPTION)
    )


def test_two_column_reading_order(two_column_pdf: Path) -> None:
    document = extract(two_column_pdf)
    blocks = document.pages[0].blocks
    texts = [block.text for block in blocks]
    assert texts[0] == "Articulo en dos columnas"
    left_heading = texts.index("Izquierda")
    left_paragraph = next(
        index
        for index, text in enumerate(texts)
        if "primera columna" in text and "varias lineas" in text
    )
    right_heading = texts.index("Derecha")
    right_paragraph = next(
        index
        for index, text in enumerate(texts)
        if "segunda columna" in text and "varias lineas" in text
    )
    assert left_heading < left_paragraph < right_heading < right_paragraph
    # Columns must never be concatenated into the same line/paragraph.
    assert all("primera columna" not in text or "segunda columna" not in text for text in texts)
    order = [block.reading_order for block in blocks]
    assert order == sorted(order)


def test_display_formula_larger_than_body_is_not_a_heading(tmp_path: Path) -> None:
    path = tmp_path / "formula.pdf"
    pdf = canvas.Canvas(str(path), pagesize=(595, 842))
    pdf.setFont("Helvetica", 11)
    pdf.drawString(72, 700, "Un cuerpo en reposo tiene una energia que depende de su masa.")
    pdf.setFont("Helvetica", 13)
    pdf.drawCentredString(297.5, 660, "E = m c c")
    pdf.setFont("Helvetica-Bold", 13)
    pdf.drawCentredString(297.5, 620, "Caso n = 2")
    pdf.save()

    blocks = extract(path).pages[0].blocks
    assert [block.type for block in blocks] == [
        BlockType.PARAGRAPH,
        BlockType.FORMULA,
        BlockType.SECTION,
    ]


def _cover(path: Path, *, centered: bool) -> Path:
    pdf = canvas.Canvas(str(path), pagesize=(595, 842))
    draw = pdf.drawCentredString if centered else pdf.drawString
    x = 297.5 if centered else 72
    pdf.setFont("Helvetica", 20)
    draw(x, 760, "Un estudio breve")
    pdf.setFont("Helvetica", 13)
    draw(x, 725, "Ana Ficticia & Luis Inventado")
    draw(x, 700, "27 de diciembre de 2026")
    pdf.setFont("Helvetica-Bold", 14)
    pdf.drawString(72, 660, "Resumen")
    pdf.setFont("Helvetica", 11)
    pdf.drawString(72, 630, "El documento describe un experimento inventado con datos ficticios.")
    pdf.save()
    return path


def test_centered_author_and_date_belong_to_the_title(tmp_path: Path) -> None:
    document = extract(_cover(tmp_path / "cover.pdf", centered=True))
    assert [block.data.get("role") for block in document.pages[0].blocks] == [
        None,
        "author",
        "date",
        None,
        None,
    ]
    tex = emit(document, tmp_path / "out").tex_path.read_text(encoding="utf-8")
    assert r"\author{Ana Ficticia \& Luis Inventado}" in tex
    assert r"\date{27 de diciembre de 2026}" in tex
    assert tex.count("Ana Ficticia") == tex.count("27 de diciembre") == 1
    assert tex.count(r"\section") + tex.count(r"\subsection") == 1


def test_left_aligned_headings_are_not_taken_as_authors(tmp_path: Path) -> None:
    document = extract(_cover(tmp_path / "left.pdf", centered=False))
    assert all("role" not in block.data for block in document.pages[0].blocks)
