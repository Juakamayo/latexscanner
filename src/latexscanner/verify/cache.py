"""Local TeX package cache helpers (warm-up and status)."""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from latexscanner.config import tex_cache_dir
from latexscanner.errors import VerificationError
from latexscanner.verify.compiler import (
    compile_tex,
    find_tectonic,
    tectonic_version,
)

#: Bumped whenever the warm-up templates change so stale caches are detected.
CACHE_WARM_VERSION = 6
_WARM_MANIFEST = ".warm-manifest.json"

#: Formula touching every math font family (letters, symbols, large symbols) in the
#: text, script and nested script sizes. Each size is a separate file in the cache.
_WARM_MATH = (
    r"\displaystyle \mathrm{E} = \alpha\Gamma \pm \infty - \bar{x}"
    r" + \sum_{i\to\infty}^{n-x_{i-1}^{2}} \frac{a_i - 1}{1 + \frac{1-x^{2-x}}{b}}"
    r" + \sqrt[3]{x - \sqrt{\frac{a}{b}}} + \int_0^1 \left(\left[\left\{\prod_{k=1}^{n} \frac{1}{x}"
    r" \right\}\right]\right)^{2} \leq \lim_{x\to 0} \ell, \forall x \in \emptyset"
)

#: Template exercising the packages of the hybrid and semantic modes and every Babel
#: language returned by ``detect_language``.
WARM_TEMPLATE = r"""\documentclass[11pt,a4paper]{article}
\usepackage{iftex}
\ifPDFTeX
  \usepackage[utf8]{inputenc}
  \usepackage[T1]{fontenc}
  \usepackage{lmodern}
\else
  \usepackage{fontspec}
\fi
\usepackage[english,spanish]{babel}
\usepackage{graphicx}
\usepackage{amsmath}
\usepackage{booktabs}
\usepackage{array}
\usepackage{tabularx}
\usepackage[absolute,overlay]{textpos}
\usepackage[hidelinks]{hyperref}
\TPGrid{1000}{1000}
\title{Calentamiento}
\author{LaTeXScanner}
\date{}
\begin{document}
\maketitle
\section{Calentamiento}
\subsection{Subsección}
Este documento solo precarga los paquetes y fuentes TeX usados por LaTeXScanner.
Texto en \textbf{negrita}, \textit{cursiva} y \texttt{monoespaciada}.
\begin{itemize}
  \item Uno
  \item Dos
\end{itemize}
\begin{equation}
  @MATH@ \tag{1}
\end{equation}
\begin{table}[htbp]
  \centering
  \caption{Tabla de ejemplo}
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
""".replace("@MATH@", _WARM_MATH)

#: Preamble of the faithful mode. It keeps the original font sizes, and each optical
#: size of Latin Modern and Computer Modern is a separate file in the cache.
WARM_FAITHFUL_TEMPLATE = r"""\documentclass{article}
\usepackage[paperwidth=595.28bp,paperheight=841.89bp,margin=0pt]{geometry}
\usepackage{iftex}
\ifPDFTeX
  \usepackage[utf8]{inputenc}
  \usepackage[T1]{fontenc}
  \usepackage{lmodern}
\else
  \usepackage{fontspec}
\fi
\usepackage[english,spanish]{babel}
\usepackage[absolute,overlay]{textpos}
\TPGrid{1000}{1000}
\usepackage{amsmath}
\usepackage{array}
\usepackage{booktabs}
\usepackage{graphicx}
\usepackage{tabularx}
\usepackage[hidelinks]{hyperref}
\pagestyle{empty}
\newcommand{\sample}[1]{\fontsize{#1bp}{#1bp}\selectfont
  Texto \textbf{negrita} \textit{cursiva}
  $@MATH@$ $\text{E}$\par}
\begin{document}
\begin{textblock}{900}(50,50)
\sample{5}\sample{6}\sample{7}\sample{8}\sample{9}\sample{10}\sample{11}
\sample{12}\sample{14}\sample{17}\sample{20}\sample{25}\sample{36}
\end{textblock}
\null\clearpage
\end{document}
""".replace("@MATH@", _WARM_MATH)

#: Plain article using default Computer Modern fonts (for arbitrary user .tex files).
WARM_PLAIN_TEMPLATE = r"""\documentclass{article}
\usepackage{amsmath}
\title{Calentamiento}
\date{}
\begin{document}
\maketitle
\section{Calentamiento}
\subsection{Subsección}
Texto de ejemplo con lista, \textbf{negrita} y \textit{cursiva}.
\begin{itemize}
  \item Uno
  \item Dos
\end{itemize}
\begin{equation}
  @MATH@ \tag{1}
\end{equation}
\end{document}
""".replace("@MATH@", _WARM_MATH)

#: Scanned documents: ruled tables, running heads and a class size like the original.
WARM_SCAN_TEMPLATE = r"""\documentclass[@SIZE@pt,letterpaper]{article}
\usepackage{iftex}
\ifPDFTeX
  \usepackage[utf8]{inputenc}
  \usepackage[T1]{fontenc}
  \usepackage{lmodern}
\else
  \usepackage{fontspec}
\fi
\usepackage[english,spanish]{babel}
\usepackage{graphicx}
\usepackage[margin=60bp,headheight=26pt]{geometry}
\usepackage{fancyhdr}
\usepackage{array}
\usepackage{multirow}
\usepackage{longtable}
\usepackage[hidelinks]{hyperref}
\pagestyle{fancy}
\fancyhf{}
\fancyfoot[L]{\small Pie \textbf{negrita}}
\fancyfoot[R]{\small Página \thepage\ de \pageref*{LastPage}}
\begin{document}
{\centering\Large\bfseries Calentamiento\par}
\section*{Sección}
\subsection*{Subsección}
\subsubsection*{Apartado}
\textbf{Negrita}, \textit{cursiva}
\begin{itemize}
  \item Uno
\end{itemize}
\begin{enumerate}
  \item Uno
\end{enumerate}
\begin{longtable}{|m{40pt}|m{40pt}|}
  \hline
  \multirow{2}{=}{\textbf{N° 1}} & 2 \\ \cline{2-2}
  & \multicolumn{1}{c|}{3} \\ \hline
\end{longtable}
\label{LastPage}
\end{document}
"""

#: Common packages for those who go on writing in the editor, which has no network.
WARM_EDITOR_TEMPLATE = r"""\documentclass[11pt,a4paper]{article}
\usepackage{fontspec}
\usepackage[english,spanish]{babel}
\usepackage{amsmath,amssymb,amsthm,mathtools,bm}
\usepackage[table,dvipsnames]{xcolor}
\usepackage{graphicx,wrapfig,float,caption,subcaption,rotating,pdflscape}
\usepackage{enumitem,multicol,multirow,makecell,booktabs,tabularx,longtable}
\usepackage{setspace,parskip,titlesec,tocloft,lastpage,fancyhdr,geometry}
\usepackage[normalem]{ulem}
\usepackage{soul,csquotes,microtype,lipsum,verbatim,listings,url,xurl}
\usepackage{cancel,eurosym,pifont,pdfpages}
\usepackage{hyperref,cleveref}
\newtheorem{teorema}{Teorema}
\begin{document}
\tableofcontents
\section{Editor}\label{sec:editor}
\lipsum[1][1-2] \enquote{cita} \uline{subrayado} \hl{resaltado} \ding{51} \euro
\textcolor{red}{color} \textsc{Versalitas} \textsf{Sans} \texttt{mono \textbf{negrita}}
\begin{teorema} $\mathbb{R}\mathcal{A}\mathfrak{g}\bm{x}\cancel{y}$ \end{teorema}
\begin{enumerate}[label=\alph*)] \item Uno \end{enumerate}
\begin{itemize} \item Uno \begin{itemize} \item Dos \end{itemize} \end{itemize}
\begin{multicols}{2} Uno \columnbreak Dos \end{multicols}
\begin{lstlisting}
codigo = 1
\end{lstlisting}
\footnote{Nota} \cref{sec:editor}
\end{document}
"""

#: Drawings and boxes, apart because they bring hundreds of files.
WARM_DRAWING_TEMPLATE = r"""\documentclass[11pt,a4paper]{article}
\usepackage{fontspec}
\usepackage[english,spanish]{babel}
\usepackage{siunitx,tikz}
\usetikzlibrary{arrows.meta,positioning,calc,shapes.geometric}
\usepackage[most]{tcolorbox}
\begin{document}
\begin{tcolorbox}[title=Caja] \SI{3}{\metre} \end{tcolorbox}
\begin{tikzpicture} \draw[-Stealth] (0,0) -- (1,1) node[right] {A}; \end{tikzpicture}
\end{document}
"""

#: The other usual classes.
WARM_CLASS_TEMPLATE = r"""\documentclass[11pt,a4paper]{@CLASS@}
\usepackage{fontspec}
\usepackage[english,spanish]{babel}
\begin{document}
\chapter{Capítulo}
\section{Sección}
\end{document}
"""

WARM_LETTER_TEMPLATE = r"""\documentclass[11pt,a4paper]{letter}
\usepackage{fontspec}
\usepackage[english,spanish]{babel}
\signature{Nombre}
\begin{document}
\begin{letter}{Destinatario}
\opening{Estimado:} Texto \closing{Atentamente,}
\end{letter}
\end{document}
"""

_WARM_TEMPLATES = {
    **{
        f"warm-scan-{size}.tex": WARM_SCAN_TEMPLATE.replace("@SIZE@", size)
        for size in ("10", "11", "12")
    },
    "warm.tex": WARM_TEMPLATE,
    "warm-faithful.tex": WARM_FAITHFUL_TEMPLATE,
    "warm-plain.tex": WARM_PLAIN_TEMPLATE,
    "warm-editor.tex": WARM_EDITOR_TEMPLATE,
    "warm-drawing.tex": WARM_DRAWING_TEMPLATE,
    "warm-letter.tex": WARM_LETTER_TEMPLATE,
    **{
        f"warm-{name}.tex": WARM_CLASS_TEMPLATE.replace("@CLASS@", name)
        for name in ("report", "book")
    },
}


@dataclass
class TexCacheStatus:
    path: Path
    exists: bool
    file_count: int
    size_bytes: int
    tectonic_path: str | None
    tectonic_version: str | None
    warm_version: int | None = None

    @property
    def templates_ready(self) -> bool:
        return self.warm_version == CACHE_WARM_VERSION


def _read_warm_version(path: Path) -> int | None:
    manifest = path / _WARM_MANIFEST
    if not manifest.is_file():
        return None
    try:
        payload = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    version = payload.get("version")
    return version if isinstance(version, int) and not isinstance(version, bool) else None


def _write_warm_manifest(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": CACHE_WARM_VERSION,
        "templates": list(_WARM_TEMPLATES),
        "warmed_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    temp = path / (_WARM_MANIFEST + ".tmp")
    temp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    temp.replace(path / _WARM_MANIFEST)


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
        warm_version=_read_warm_version(path),
    )


def warm_tex_cache(
    *,
    tectonic_path: str | Path | None = None,
    timeout: float = 600.0,
) -> Path:
    """Populate the local TeX package cache (explicit network operation)."""

    with tempfile.TemporaryDirectory(prefix="latexscanner-cache-") as tmp:
        work_dir = Path(tmp)
        for name, template in _WARM_TEMPLATES.items():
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
    target = tex_cache_dir()
    _write_warm_manifest(target)
    return target


__all__ = [
    "CACHE_WARM_VERSION",
    "WARM_FAITHFUL_TEMPLATE",
    "WARM_PLAIN_TEMPLATE",
    "WARM_TEMPLATE",
    "TexCacheStatus",
    "tex_cache_status",
    "warm_tex_cache",
]
