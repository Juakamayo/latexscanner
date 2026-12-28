from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from latexscanner.benchmark import compile_offline_metric, load_fixtures
from latexscanner.cli import app
from latexscanner.ingest import extract
from latexscanner.latex.emitter import OutputMode, emit
from latexscanner.verify import compile_tex, tex_cache_status, verify_tex, warm_tex_cache

TECTONIC = shutil.which("tectonic") or ""

pytestmark = [
    pytest.mark.latex,
    pytest.mark.skipif(not TECTONIC, reason="tectonic not installed"),
]

runner = CliRunner()


@pytest.fixture(scope="module")
def warmed_cache(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """A cache holding only what ``cache warm`` downloads.

    Sharing the user's cache would hide gaps in the warm-up templates, because
    online compilations add their packages to it.
    """

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("LATEXSCANNER_TEX_CACHE", str(tmp_path_factory.mktemp("texcache")))
        target = warm_tex_cache(tectonic_path=TECTONIC, timeout=600)
        assert tex_cache_status(TECTONIC).file_count > 0
        yield target


def test_warm_cache_allows_offline_compile(warmed_cache: Path, tmp_path: Path) -> None:
    del warmed_cache
    tex_path = tmp_path / "main.tex"
    tex_path.write_text(
        "\\documentclass{article}\n"
        "\\usepackage{amsmath}\n"
        "\\begin{document}\n"
        "$E = mc^2$\n"
        "\\end{document}\n",
        encoding="utf-8",
    )
    result = compile_tex(tex_path, offline=True, tectonic_path=TECTONIC)
    assert result.ok, result.output
    assert result.pdf_path is not None and result.pdf_path.is_file()


def test_verify_tex_autofixes_broken_document_offline(warmed_cache: Path, tmp_path: Path) -> None:
    del warmed_cache
    tex_path = tmp_path / "broken.tex"
    tex_path.write_text(
        "\\documentclass{article}\n"
        "\\begin{document}\n"
        "\\href{https://example.invalid}{web}\n"
        "A & B\n"
        "\\begin{itemize}\n"
        "\\item uno\n"
        "\\end{itemize}\n"
        "\\begin{tabularx}{\\linewidth}{XX}\n"
        "\\toprule\n"
        "Producto & Precio \\\\\n"
        "\\bottomrule\n"
        "\\end{tabularx}\n"
        "\\end{document}\n",
        encoding="utf-8",
    )
    result = verify_tex(tex_path, offline=True, tectonic_path=TECTONIC)
    assert result.ok, [error.message for error in result.errors]
    assert result.pdf_path is not None and result.pdf_path.is_file()
    assert result.fixes
    fixed = tex_path.read_text(encoding="utf-8")
    assert "usepackage" in fixed and "hyperref" in fixed
    assert r"\usepackage{booktabs}" in fixed
    assert r"\usepackage{tabularx}" in fixed
    assert r"A \& B" in fixed
    assert r"\end{itemize}" in fixed


def test_cli_verify_offline(warmed_cache: Path, tmp_path: Path) -> None:
    del warmed_cache
    tex_path = tmp_path / "doc.tex"
    tex_path.write_text(
        "\\documentclass{article}\n\\begin{document}\nHola & mundo\n\\end{document}\n",
        encoding="utf-8",
    )
    result = runner.invoke(app, ["verify", str(tex_path), "--offline"])
    assert result.exit_code == 0, result.stdout
    assert "Verificación" in result.stdout
    assert (tmp_path / "doc.pdf").is_file()
    assert r"Hola \& mundo" in tex_path.read_text(encoding="utf-8")


@pytest.mark.parametrize("mode", list(OutputMode))
def test_benchmark_fixtures_compile_offline_after_warm_up(
    warmed_cache: Path, tmp_path: Path, mode: OutputMode
) -> None:
    """Covers Spanish and English documents, tables and formulas."""

    del warmed_cache
    fixtures = load_fixtures(Path(__file__).parents[1] / "benchmarks" / "fixtures").fixtures
    tex_paths = [
        emit(extract(fixture.source), tmp_path / fixture.entry.id, mode).tex_path
        for fixture in fixtures
        if fixture.entry.kind != "scanned"
    ]
    result = compile_offline_metric(tex_paths)
    assert (result.status, result.percent) == ("measured", 100.0)


def test_tex_pdf_round_trip(warmed_cache: Path, tmp_path: Path) -> None:
    """TeX engines store no space characters, unlike the synthetic fixtures."""

    del warmed_cache
    tex_path = tmp_path / "paper.tex"
    tex_path.write_text(
        "\\documentclass{article}\n\\usepackage{amsmath}\n\\begin{document}\n"
        "\\section{Introduction}\n"
        "An ordinary paragraph with enough words to be wrapped over more than one line of "
        "the page, so that justified spaces are stretched and shrunk.\n"
        "\\begin{equation} x_{1} + y^{2} = \\alpha z \\end{equation}\n"
        "\\end{document}\n",
        encoding="utf-8",
    )
    compiled = compile_tex(tex_path, offline=True, tectonic_path=TECTONIC)
    assert compiled.pdf_path is not None, compiled.output

    result = emit(extract(compiled.pdf_path), tmp_path / "out")
    tex = result.tex_path.read_text(encoding="utf-8")
    assert "An ordinary paragraph with enough words to be wrapped over more than one line" in tex
    assert r"\section*{1 Introduction}" in tex
    assert r"x_{1} + y^{2} = \alpha z \tag{1}" in tex
    assert verify_tex(result.tex_path, offline=True, tectonic_path=TECTONIC).ok


@pytest.mark.parametrize("mode", list(OutputMode))
def test_display_math_compiles_offline(
    warmed_cache: Path, tmp_path: Path, mode: OutputMode
) -> None:
    """Roots, integrals and limits need fonts that simple formulas do not use."""

    del warmed_cache
    source = Path(__file__).parent / "data" / "formulas-pdftex.pdf"
    tex_path = emit(extract(source), tmp_path, mode).tex_path
    assert verify_tex(tex_path, offline=True, tectonic_path=TECTONIC).ok
