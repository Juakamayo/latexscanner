"""Entry point of the packaged backend: uses the TeX engine shipped beside it."""

from __future__ import annotations

import multiprocessing
import os
import sys
from pathlib import Path


def _use_bundled_tex() -> None:
    root = Path(sys.executable).resolve().parent
    tectonic = root / "tex" / ("tectonic.exe" if os.name == "nt" else "tectonic")
    if tectonic.is_file():
        os.environ.setdefault("LATEXSCANNER_TECTONIC", str(tectonic))
        os.environ.setdefault("LATEXSCANNER_TEX_CACHE", str(root / "tex" / "cache"))


def _restore_library_path() -> None:
    """Undo the bootloader's change so child programs load system libraries."""

    original = os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
    if original is not None:
        os.environ["LD_LIBRARY_PATH"] = original
    else:
        os.environ.pop("LD_LIBRARY_PATH", None)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    _use_bundled_tex()
    if sys.platform == "linux":
        _restore_library_path()

    from latexscanner.api.server import main

    main()
