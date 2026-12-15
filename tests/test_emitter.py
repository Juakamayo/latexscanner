from __future__ import annotations

from pathlib import Path

import pytest

from latexscanner.ingest import extract
from latexscanner.ir.schema import Block, BlockType, Document, Page, TextStyle
from latexscanner.latex import OutputMode, emit


@pytest.fixture
def tex(sample_pdf: Path, tmp_path: Path) -> str:
    document = extract(sample_pdf)
    result = emit(document, tmp_path / "out")
    return result.tex_path.read_text(encoding="utf-8")


def test_writes_main_tex(sample_pdf: Path, tmp_path: Path) -> None:
    document = extract(sample_pdf)
    result = emit(document, tmp_path / "out")
    assert result.tex_path == tmp_path / "out" / "main.tex"
    assert result.tex_path.is_file()


def test_document_skeleton(tex: str) -> None:
    assert r"\documentclass" in tex
    assert r"\begin{document}" in tex
    assert r"\end{document}" in tex
    assert tex.rstrip().endswith(r"\end{document}")


def test_title_block(tex: str) -> None:
    assert r"\title{Informe de Prueba}" in tex
    assert r"\maketitle" in tex


def test_sections_and_lists(tex: str) -> None:
    assert r"\section{Resultados}" in tex
    assert r"\begin{itemize}" in tex
    assert r"\item Primer elemento de la lista" in tex


def test_escapes_special_characters(tex: str) -> None:
    assert r"50\%" in tex
    assert r"\&" in tex
    assert r"\#1\_2" in tex
    assert r"\{x\}" in tex


def test_language_package(tex: str) -> None:
    assert r"\usepackage[spanish]{babel}" in tex


def test_semantic_mode_works(sample_pdf: Path, tmp_path: Path) -> None:
    document = extract(sample_pdf)
    result = emit(document, tmp_path / "semantic", OutputMode.SEMANTIC)
    assert result.tex_path.is_file()


def test_rich_pdf_hybrid_emits_table_figure_caption_and_formula(
    rich_pdf: Path, tmp_path: Path
) -> None:
    document = extract(rich_pdf)
    result = emit(document, tmp_path / "out")
    tex = result.tex_path.read_text(encoding="utf-8")
    assert r"\usepackage{booktabs}" in tex
    assert r"\usepackage{tabularx}" in tex
    assert r"\usepackage{graphicx}" in tex
    assert r"\usepackage{amsmath}" in tex
    assert r"\begin{table}[htbp]" in tex
    assert r"\toprule" in tex
    assert r"\midrule" in tex
    assert r"\bottomrule" in tex
    assert "Producto" in tex and "Manzanas" in tex and "5,60" in tex
    assert r"\begin{figure}[htbp]" in tex
    assert r"\includegraphics" in tex
    assert "assets/" in tex
    assert r"\caption{Figura 1: Resultados de ventas.}" in tex
    assert r"\begin{equation}" in tex
    assert result.assets and result.assets[0].is_file()


def test_rich_pdf_semantic_uses_inline_blocks(rich_pdf: Path, tmp_path: Path) -> None:
    document = extract(rich_pdf)
    result = emit(document, tmp_path / "out", OutputMode.SEMANTIC)
    tex = result.tex_path.read_text(encoding="utf-8")
    assert r"\begin{table}" not in tex
    assert r"\begin{figure}" not in tex
    assert r"\begin{center}" in tex
    assert r"\includegraphics" in tex
    assert r"\textit{Figura 1: Resultados de ventas.}" in tex
    assert r"\begin{equation*}" in tex


def test_faithful_mode_positions_blocks(sample_pdf: Path, tmp_path: Path) -> None:
    document = extract(sample_pdf)
    result = emit(document, tmp_path / "faithful", OutputMode.FAITHFUL)
    tex = result.tex_path.read_text(encoding="utf-8")
    assert r"\usepackage[absolute,overlay]{textpos}" in tex
    assert r"\TPGrid{1000}{1000}" in tex
    assert r"\begin{textblock}" in tex
    assert r"\null\clearpage" in tex
    assert r"\maketitle" not in tex
    assert r"\pagestyle{empty}" in tex


def test_table_from_html_and_rows_fallbacks(tmp_path: Path) -> None:
    document = Document(
        pages=[
            Page(
                index=0,
                width=595,
                height=842,
                blocks=[
                    Block(
                        id="p1-b1",
                        type=BlockType.TABLE,
                        data={
                            "html": "<table><tr><th>A</th><th>B</th></tr>"
                            "<tr><td>1</td><td>x &amp; y</td></tr></table>"
                        },
                        reading_order=0,
                    ),
                    Block(
                        id="p1-b2",
                        type=BlockType.TABLE,
                        text="| C | D |\n|---|---|\n| 2 | 3 |",
                        reading_order=1,
                    ),
                ],
            )
        ]
    )
    result = emit(document, tmp_path / "out")
    tex = result.tex_path.read_text(encoding="utf-8")
    assert r"\textbf{A} & \textbf{B}" in tex
    assert r"1 & x \& y" in tex
    assert r"\textbf{C} & \textbf{D}" in tex


def test_formula_without_model_uses_text_fallback(tmp_path: Path) -> None:
    document = Document(
        pages=[
            Page(
                index=0,
                width=595,
                height=842,
                blocks=[
                    Block(
                        id="p1-b1",
                        type=BlockType.FORMULA,
                        text="E = mc^2",
                        style=TextStyle(font_size=12),
                        reading_order=0,
                    )
                ],
            )
        ]
    )
    result = emit(document, tmp_path / "out")
    tex = result.tex_path.read_text(encoding="utf-8")
    assert r"\begin{equation}" in tex
    assert r"\text{E = mc\textasciicircum{}2}" in tex


def test_formula_uses_latex_payload(tmp_path: Path) -> None:
    document = Document(
        pages=[
            Page(
                index=0,
                width=595,
                height=842,
                blocks=[
                    Block(
                        id="p1-b1",
                        type=BlockType.FORMULA,
                        text="ignored fallback",
                        data={"latex": r"$x^2 + y^2 = r^2$"},
                        reading_order=0,
                    )
                ],
            )
        ]
    )
    result = emit(document, tmp_path / "out")
    tex = result.tex_path.read_text(encoding="utf-8")
    assert "x^2 + y^2 = r^2" in tex
    assert "ignored fallback" not in tex
    assert "$" not in tex.split(r"\begin{equation}", 1)[1].split(r"\end{equation}", 1)[0]


def test_missing_figure_warns_and_is_skipped(tmp_path: Path) -> None:
    document = Document(
        pages=[
            Page(
                index=0,
                width=595,
                height=842,
                blocks=[
                    Block(
                        id="p1-b1",
                        type=BlockType.FIGURE,
                        data={"image": "missing.png"},
                        reading_order=0,
                    )
                ],
            )
        ]
    )
    result = emit(document, tmp_path / "out")
    assert result.warnings
    assert result.assets == []
