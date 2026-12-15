from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from latexscanner.ingest import extract
from latexscanner.latex import OutputMode, emit

TECTONIC = shutil.which("tectonic") or ""


def _compile(tex_path: Path) -> None:
    completed = subprocess.run(
        [TECTONIC, "-X", "compile", str(tex_path)],
        cwd=tex_path.parent,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert (tex_path.parent / "main.pdf").is_file()


@pytest.mark.latex
@pytest.mark.skipif(not TECTONIC, reason="tectonic not installed")
def test_generated_tex_compiles(sample_pdf: Path, tmp_path: Path) -> None:
    document = extract(sample_pdf)
    result = emit(document, tmp_path / "out")
    _compile(result.tex_path)


@pytest.mark.latex
@pytest.mark.skipif(not TECTONIC, reason="tectonic not installed")
@pytest.mark.parametrize(
    ("mode", "folder"),
    [
        (OutputMode.HYBRID, "hybrid"),
        (OutputMode.SEMANTIC, "semantic"),
        (OutputMode.FAITHFUL, "faithful"),
    ],
)
def test_rich_pdf_compiles_in_all_modes(
    rich_pdf: Path, tmp_path: Path, mode: OutputMode, folder: str
) -> None:
    document = extract(rich_pdf)
    result = emit(document, tmp_path / folder, mode)
    _compile(result.tex_path)


@pytest.mark.latex
@pytest.mark.skipif(not TECTONIC, reason="tectonic not installed")
def test_two_column_pdf_compiles(two_column_pdf: Path, tmp_path: Path) -> None:
    document = extract(two_column_pdf)
    result = emit(document, tmp_path / "out")
    _compile(result.tex_path)
