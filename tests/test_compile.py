from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from latexscanner.ingest import extract
from latexscanner.latex import emit

TECTONIC = shutil.which("tectonic") or ""


@pytest.mark.latex
@pytest.mark.skipif(not TECTONIC, reason="tectonic not installed")
def test_generated_tex_compiles(sample_pdf: Path, tmp_path: Path) -> None:
    document = extract(sample_pdf)
    result = emit(document, tmp_path / "out")

    completed = subprocess.run(
        [TECTONIC, "-X", "compile", str(result.tex_path)],
        cwd=result.tex_path.parent,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert (result.tex_path.parent / "main.pdf").is_file()
