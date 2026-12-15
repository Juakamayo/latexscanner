from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from latexscanner.cli import app
from latexscanner.verify import compile_tex, tex_cache_status, verify_tex, warm_tex_cache

TECTONIC = shutil.which("tectonic") or ""

pytestmark = [
    pytest.mark.latex,
    pytest.mark.skipif(not TECTONIC, reason="tectonic not installed"),
]

runner = CliRunner()


@pytest.fixture(scope="module")
def warmed_cache() -> Path:
    target = warm_tex_cache(tectonic_path=TECTONIC, timeout=600)
    assert tex_cache_status(TECTONIC).file_count > 0
    return target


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
