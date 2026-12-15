from __future__ import annotations

from pathlib import Path

import pytest

from latexscanner.ingest import extract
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


def test_faithful_mode_not_implemented(sample_pdf: Path, tmp_path: Path) -> None:
    document = extract(sample_pdf)
    with pytest.raises(NotImplementedError):
        emit(document, tmp_path / "faithful", OutputMode.FAITHFUL)
