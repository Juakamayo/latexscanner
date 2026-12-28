from __future__ import annotations

import subprocess
import sys
from pathlib import Path

FILES = Path(__file__).parents[1] / "benchmarks" / "fixtures" / "files"

_STRESS = """
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from latexscanner.preprocess.render import pdf_page_count, render_pdf_page

paths = [Path(name) for name in sys.argv[1:]]

def work(index):
    path = paths[index % len(paths)]
    assert pdf_page_count(path) >= 1
    return render_pdf_page(path, 0, dpi=60).size

with ThreadPoolExecutor(6) as pool:
    assert len(list(pool.map(work, range(150)))) == 150
"""


def test_pages_can_be_rendered_from_several_threads() -> None:
    """The desktop app requests previews while a job renders pages for OCR.

    PDFium is not thread-safe: without a lock it corrupts the heap and kills the
    process, so the check runs in a child process.
    """

    names = ("scanned-es-01.pdf", "digital-en-01.pdf", "mixed-es-01.pdf")
    result = subprocess.run(
        [sys.executable, "-c", _STRESS, *(str(FILES / name) for name in names)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr[-500:]
