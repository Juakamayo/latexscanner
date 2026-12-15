"""Local TeX package cache helpers (warm-up and status)."""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path

from latexscanner.config import tex_cache_dir
from latexscanner.errors import VerificationError
from latexscanner.verify.compiler import (
    compile_tex,
    find_tectonic,
    tectonic_version,
)

#: Template exercising every package emitted by LaTeXScanner (hybrid + faithful).
WARM_TEMPLATE = r"""\documentclass[11pt,a4paper]{article}
\usepackage{iftex}
\ifPDFTeX
  \usepackage[utf8]{inputenc}
  \usepackage[T1]{fontenc}
  \usepackage{lmodern}
\else
  \usepackage{fontspec}
\fi
\usepackage[spanish]{babel}
\usepackage{graphicx}
\usepackage{amsmath}
\usepackage{booktabs}
\usepackage{array}
\usepackage{tabularx}
\usepackage[absolute,overlay]{textpos}
\usepackage[hidelinks]{hyperref}
\TPGrid{1000}{1000}
\begin{document}
\section{Calentamiento}
Este documento solo precarga los paquetes TeX usados por LaTeXScanner.
\begin{itemize}
  \item Uno
  \item Dos
\end{itemize}
\begin{equation}
  E = mc^2 + \sum_{i=1}^{n} \frac{a_i}{b_i}
\end{equation}
\begin{table}[htbp]
  \centering
  \begin{tabularx}{\linewidth}{>{\raggedright\arraybackslash}X>{\raggedright\arraybackslash}X}
    \toprule
    Columna & Valor \\
    \midrule
    Ejemplo & 42 \\
    \bottomrule
  \end{tabularx}
\end{table}
\begin{textblock}{100}(10,10)Texto\end{textblock}
\href{https://example.invalid}{enlace}
\null\clearpage
\end{document}
"""

#: Plain article using default Computer Modern fonts (for arbitrary user .tex files).
WARM_PLAIN_TEMPLATE = r"""\documentclass{article}
\usepackage{amsmath}
\begin{document}
\section{Calentamiento}
Texto de ejemplo con lista.
\begin{itemize}
  \item Uno
  \item Dos
\end{itemize}
\begin{equation}
  E = mc^2 + \sum_{i=1}^{n} \frac{a_i}{b_i}
\end{equation}
\end{document}
"""


@dataclass
class TexCacheStatus:
    path: Path
    exists: bool
    file_count: int
    size_bytes: int
    tectonic_path: str | None
    tectonic_version: str | None


def _directory_stats(path: Path) -> tuple[int, int]:
    if not path.is_dir():
        return 0, 0
    count = 0
    size = 0
    try:
        for entry in path.rglob("*"):
            if entry.is_file():
                count += 1
                size += entry.stat().st_size
    except OSError:
        pass
    return count, size


def tex_cache_status(tectonic_path: str | Path | None = None) -> TexCacheStatus:
    """Return cache directory statistics and Tectonic availability."""

    path = tex_cache_dir()
    count, size = _directory_stats(path)
    executable = find_tectonic(tectonic_path)
    return TexCacheStatus(
        path=path,
        exists=path.is_dir(),
        file_count=count,
        size_bytes=size,
        tectonic_path=executable,
        tectonic_version=tectonic_version(tectonic_path) if executable else None,
    )


def warm_tex_cache(
    *,
    tectonic_path: str | Path | None = None,
    timeout: float = 600.0,
) -> Path:
    """Populate the local TeX package cache (explicit network operation)."""

    with tempfile.TemporaryDirectory(prefix="latexscanner-cache-") as tmp:
        work_dir = Path(tmp)
        for name, template in (
            ("warm.tex", WARM_TEMPLATE),
            ("warm-plain.tex", WARM_PLAIN_TEMPLATE),
        ):
            tex_path = work_dir / name
            tex_path.write_text(template, encoding="utf-8")
            result = compile_tex(
                tex_path,
                offline=False,
                output_dir=work_dir,
                timeout=timeout,
                tectonic_path=tectonic_path,
            )
            if not result.ok:
                details = "; ".join(error.message for error in result.errors[:3])
                suffix = f": {details}" if details else ""
                raise VerificationError(f"No se pudo calentar la caché TeX{suffix}")
    return tex_cache_dir()


__all__ = [
    "WARM_PLAIN_TEMPLATE",
    "WARM_TEMPLATE",
    "TexCacheStatus",
    "tex_cache_status",
    "warm_tex_cache",
]
