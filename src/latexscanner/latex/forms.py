"""LaTeX for scanned documents: ruled tables, signatures, title and page style."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median
from typing import Any

from latexscanner.ir.schema import Block, BlockSource, BlockType, Document
from latexscanner.latex.escaping import escape
from latexscanner.review import mark, mark_handwriting, strip

#: Rows above which a table may need to continue on the next page.
_LONG_TABLE_ROWS = 28
_PAGE_OF = re.compile(
    r"^(?P<word>page|p[\u00e1a]gina|p[\u00e1a]g\.?)?\s*\d+(?P<of>\s*(?:/|of|de)\s*)?(?(of)\d+)$",
    re.IGNORECASE,
)
_PAPERS = {"a4paper": (595.3, 841.9), "letterpaper": (612.0, 792.0), "legalpaper": (612.0, 1008.0)}
_FURNITURE = {BlockType.HEADER, BlockType.FOOTER, BlockType.PAGE_NUMBER}


@dataclass
class Images:
    """Images cut out while reading the scan, and which of them were used."""

    directory: Path
    folder: str
    used: list[Path] = field(default_factory=list)

    def include(self, entry: dict[str, Any], available: float, *, inline: bool = False) -> str:
        """Image at its printed size, or as wide as the ``available`` points."""

        name = entry.get("image")
        if not isinstance(name, str) or not (self.directory / name).is_file():
            return ""
        self.used.append(self.directory / name)
        width = float(entry.get("width", available))
        size = rf"{width:.0f}bp" if width < available else r"\linewidth"
        command = (
            rf"\manuscrito{{{size}}}{{{self.folder}/{name}}}"
            if inline
            else rf"\includegraphics[width={size}]{{{self.folder}/{name}}}"
        )
        return mark_handwriting(command, entry) if name.startswith("manuscrito") else command


def is_scan(document: Document) -> bool:
    return any(block.source is BlockSource.OCR for page in document.pages for block in page.blocks)


def is_grid(block: Block) -> bool:
    return isinstance(block.data.get("grid"), dict)


def has_grid(document: Document) -> bool:
    return any(is_grid(block) for page in document.pages for block in page.blocks)


def _margins(document: Document) -> tuple[float, float, float]:
    """Side, top and bottom margins of the original, in points."""

    sides: list[float] = []
    tops: list[float] = []
    bottoms: list[float] = []
    for page in document.pages:
        boxes = [b.bbox for b in page.blocks if b.bbox is not None and b.type not in _FURNITURE]
        if boxes:
            sides += [min(b.x0 for b in boxes), page.width - max(b.x1 for b in boxes)]
            tops.append(min(b.y0 for b in boxes))
            bottoms.append(page.height - max(b.y1 for b in boxes))
    if not sides:
        return 72.0, 72.0, 72.0
    return (
        min(85.0, max(42.0, median(sides))),
        min(72.0, max(40.0, min(tops))),
        min(72.0, max(50.0, min(bottoms))),
    )


def _paper(document: Document) -> tuple[str, float]:
    """Closest standard paper and its width: scanners crop a few millimetres."""

    page = document.pages[0]
    for name, (width, height) in sorted(
        _PAPERS.items(),
        key=lambda item: abs(item[1][0] - page.width) + abs(item[1][1] - page.height),
    ):
        if abs(width - page.width) < 0.05 * width and abs(height - page.height) < 0.05 * height:
            return name, width
        if abs(width - page.height) < 0.05 * width and abs(height - page.width) < 0.05 * height:
            return f"{name},landscape", height
    # Photos have no real size: keep their orientation on A4.
    return ("a4paper,landscape", 841.9) if page.width > page.height else ("a4paper", 595.3)


def text_width(document: Document) -> float:
    return _paper(document)[1] - 2 * _margins(document)[0]


def document_class(document: Document) -> str:
    sizes = [
        block.style.font_size
        for page in document.pages
        for block in page.blocks
        if block.type is BlockType.PARAGRAPH and block.style.font_size and len(block.text) > 40
    ]
    body = median(sizes) if sizes else 11.0
    size = 10 if body < 10.5 else 11 if body < 11.5 else 12
    return rf"\documentclass[{size}pt,{_paper(document)[0]}]{{article}}"


def _page_number(text: str) -> str | None:
    match = _PAGE_OF.match(text)
    if match is None:
        return None
    word = escape(match["word"] or "")
    total = f"{match['of'].rstrip()} \\pageref*{{LastPage}}" if match["of"] else ""
    if total and not total.startswith((" ", "/")):
        total = " " + total
    return f"{word} \\thepage{total}".strip().replace(r"\thepage ", r"\thepage\ ")


def _page_style(document: Document) -> list[str]:
    """Running heads and feet, taking for each place its most repeated text."""

    slots: dict[str, Counter[str]] = {}
    doubtful: dict[str, str] = {}
    for page in document.pages:
        found: dict[str, list[str]] = {}
        for block in page.blocks:
            text = block.text.strip()
            if block.type not in _FURNITURE or block.bbox is None or not text:
                continue
            middle = (block.bbox.x0 + block.bbox.x1) / 2 / page.width
            side = "L" if middle < 0.4 else "R" if middle > 0.6 else "C"
            place = "head" if block.bbox.y0 < page.height / 2 else "foot"
            found.setdefault(rf"\fancy{place}[{side}]", []).append(
                _page_number(text) or escape(text)
            )
            if not _page_number(text):
                doubtful.setdefault(escape(text), escape(marked(block).strip()))
        for slot, texts in found.items():
            slots.setdefault(slot, Counter())[r" \\ ".join(texts)] += 1
    if not slots:
        return [r"\pagestyle{empty}"]

    def with_doubts(texts: Counter[str]) -> str:
        parts = texts.most_common(1)[0][0].split(r" \\ ")
        return r" \\ ".join(doubtful.get(part, part) for part in parts)

    commands = [rf"{slot}{{\small {with_doubts(texts)}}}" for slot, texts in sorted(slots.items())]
    return [
        r"\pagestyle{fancy}",
        r"\fancyhf{}",
        r"\renewcommand{\headrulewidth}{0pt}",
        *commands,
    ]


def table_lines(document: Document) -> list[str]:
    """Packages and commands of the ruled tables."""

    if not has_grid(document):
        return []
    return [
        r"\usepackage{array}",
        r"\usepackage{multirow}",
        r"\usepackage{longtable}",
        "",
        "% Columnas con ancho proporcional a la línea: izquierda, centro y derecha.",
        *(
            rf"\newcolumntype{{{name}}}[1]{{>{{{align}\arraybackslash}}"
            r"m{\dimexpr#1\linewidth-2\tabcolsep-\arrayrulewidth\relax}}"
            for name, align in (
                ("L", r"\raggedright"),
                ("C", r"\centering"),
                ("R", r"\raggedleft"),
            )
        ),
        "% Imagen de un texto manuscrito, centrada en su fila.",
        r"\newcommand{\manuscrito}[2]{%",
        r"  \raisebox{\dimexpr0.6ex-0.5\height\relax}[1.6ex][0pt]{%",
        r"    \includegraphics[width=#1]{#2}}}",
    ]


def preamble_lines(document: Document) -> list[str]:
    """Page and paragraph settings that give the output the look of the original."""

    side, top, bottom = _margins(document)
    if any(b.type is BlockType.HEADER for page in document.pages for b in page.blocks):
        top = max(top, 64.0)
    lines = [
        rf"\usepackage[hmargin={side:.0f}bp,top={top:.0f}bp,bottom={bottom:.0f}bp,"
        r"headheight=26pt,headsep=12pt,footskip=26pt]{geometry}",
        r"\usepackage{fancyhdr}",
    ]
    lines += table_lines(document)
    lines += [
        "",
        r"\setcounter{secnumdepth}{0}",
        r"\setlength{\parindent}{0pt}",
        r"\setlength{\parskip}{6pt plus 2pt}",
        *_page_style(document),
    ]
    return lines


def _note(entry: dict[str, Any]) -> str:
    """Unverified reading of handwriting, as a comment beside its image."""

    guess = " ".join(str(entry.get("guess", "")).split())
    return f"% Manuscrito; lectura automática sin verificar: {guess}\n" if guess else ""


def emit_grid(block: Block, images: Images, width: float) -> str:
    """Ruled table with the proportions, spans and alignment of the original."""

    grid = block.data["grid"]
    # A hair less than the line, so that the outer border also fits.
    fractions = [round(float(value) * 0.998, 3) for value in grid["columns"]]
    cells: list[dict[str, Any]] = grid["cells"]
    columns = len(fractions)
    count = max(int(cell["row"]) + int(cell.get("rowspan", 1)) for cell in cells)
    by_place = {(int(cell["row"]), int(cell["col"])): cell for cell in cells}
    # A table narrower than the text keeps its width.
    scale = 1.0
    if block.bbox is not None and block.bbox.width < 0.93 * width:
        scale = block.bbox.width / width
    fractions = [round(value * scale, 3) for value in fractions]

    aligns: list[str] = []
    for col in range(columns):
        votes = Counter(
            str(cell["align"])
            for (row, c), cell in by_place.items()
            if c == col and "align" in cell and (row or count < 3)
        )
        aligns.append(votes.most_common(1)[0][0] if votes else "l")

    header = [cell for (row, _), cell in by_place.items() if row == 0 and cell["text"]]
    has_header = count > _LONG_TABLE_ROWS and all(cell.get("bold") for cell in header)
    covered = {
        (r, c)
        for (row, col), cell in by_place.items()
        for r in range(row + 1, row + int(cell.get("rowspan", 1)))
        for c in range(col, col + int(cell.get("colspan", 1)))
    }

    usual = float(grid.get("row_height", 18))
    heights = [float(value) for value in grid.get("row_heights", [])] or [usual] * count
    lines: list[str] = []
    for row in range(count):
        text_lines = 1
        parts: list[str] = []
        col = 0
        while col < columns:
            cell = by_place.get((row, col), {})
            above = next(
                (
                    int(other.get("colspan", 1))
                    for (r, c), other in by_place.items()
                    if c == col and r < row < r + int(other.get("rowspan", 1))
                ),
                1,
            )
            span, rowspan = int(cell.get("colspan", above)), int(cell.get("rowspan", 1))
            share = sum(fractions[col : col + span])
            content = escape(mark(str(cell.get("text", "")), cell.get("doubts", [])))
            if content and cell.get("bold"):
                content = rf"\textbf{{{content}}}"
            room = share * width - 13
            text_lines = max(text_lines, 1 + int(len(strip(content)) * 5 / max(room, 5)))
            tall = float(cell.get("height", 0)) > 1.4 * usual
            picture = images.include(cell, room, inline=not tall)
            if picture and tall:
                text_lines = 1 + int(float(cell["height"]) / 12)
            content = f"{content} {picture}".strip()
            if rowspan > 1 and content:
                content = rf"\multirow{{{rowspan}}}{{=}}{{{content}}}"
            align = str(cell.get("align", aligns[col]))
            if span > 1 or (cell.get("text") and align != aligns[col]):
                left = "|" if col == 0 else ""
                spec = f"{left}{align.upper()}{{{share:.3f}}}|"
                content = rf"\multicolumn{{{span}}}{{{spec}}}{{{content}}}"
            parts.append(("\n" + _note(cell) if picture and cell.get("guess") else "") + content)
            col += span
        # Cells that continue from the row above have no line between them.
        continued = {c for r, c in covered if r == row + 1}
        rule = (
            "".join(rf"\cline{{{c + 1}-{c + 1}}}" for c in range(columns) if c not in continued)
            if continued
            else r"\hline"
        )
        # Rows left higher than the rest, usually to write in them.
        extra = heights[row] - usual - 12 * (text_lines - 1)
        end = rf"\\[{extra:.0f}bp]" if extra > 0.4 * usual else r"\\"
        lines.append(f"  {' & '.join(parts).strip()} {end} {rule}")
        if row == 0 and has_header:
            lines.append(r"  \endhead")

    stretch = min(1.9, max(1.1, usual / 12.8))
    environment = "longtable" if count > _LONG_TABLE_ROWS else "tabular"
    spec = "|".join(
        f"{align.upper()}{{{share:.3f}}}" for share, align in zip(fractions, aligns, strict=True)
    )
    return "\n".join(
        [
            rf"{{\centering\renewcommand{{\arraystretch}}{{{stretch:.2f}}}",
            rf"\begin{{{environment}}}{{@{{}}|{spec}|@{{}}}}",
            r"  \hline",
            *lines,
            rf"\end{{{environment}}}\par}}",
        ]
    )


def emit_signatures(block: Block, images: Images, width: float) -> str:
    """Signature lines side by side, with the signature or stamp over each one."""

    entries: list[dict[str, Any]] = block.data["signatures"]
    share = min(0.45, 0.94 / len(entries))
    parts: list[str] = []
    for entry in entries:
        picture = images.include(entry, 0.9 * share * width)
        lines = mark("\n".join(entry["label"]), entry.get("doubts", [])).split("\n")
        label = r" \\ ".join(escape(line) for line in lines)
        parts.append(
            "\n".join(
                [
                    rf"\begin{{minipage}}[t]{{{share:.2f}\linewidth}}\centering",
                    rf"  {picture} \\[-2pt]" if picture else r"  \vspace*{3\baselineskip}",
                    r"  \rule{\linewidth}{0.4pt} \\",
                    f"  {label}",
                    r"\end{minipage}",
                ]
            )
        )
    # Aligned by their lines: each block hangs from the bottom of its image.
    parts = [
        part.replace("[t]", "[b]") if len({len(e["label"]) for e in entries}) == 1 else part
        for part in parts
    ]
    if len(parts) == 1:
        return "\n".join([r"\begin{center}", parts[0], r"\end{center}"])
    return "\n".join([r"\bigskip", "\\hfill\n".join(parts)])


def emit_image(block: Block, images: Images, width: float) -> str:
    align = {"center": "center", "right": "flushright"}.get(
        block.style.alignment or "", "flushleft"
    )
    picture = images.include(block.data, width)
    if not picture:
        return ""
    return f"{_note(block.data)}\\begin{{{align}}}\n{picture}\n\\end{{{align}}}"


def marked(block: Block) -> str:
    """Text of the block, with the words that may be wrong marked."""

    return mark(block.text, block.data.get("doubts", []))


def emit_title(block: Block) -> str:
    start = {None: r"\raggedright", "right": r"\raggedleft"}.get(
        block.style.alignment, r"\centering"
    )
    return rf"{{{start}\Large\bfseries {escape(marked(block))}\par}}"


def emit_paragraph(block: Block, content: str) -> str:
    if "\n" in block.text.strip():
        content = " \\\\\n".join(escape(line) for line in marked(block).strip().split("\n"))
    if block.style.bold:
        content = rf"\textbf{{{content}}}"
    command = {"center": r"\centering", "right": r"\raggedleft"}.get(block.style.alignment or "")
    return rf"{{{command} {content}\par}}" if command else content


def handwriting_count(document: Document) -> int:
    count = 0
    for page in document.pages:
        for block in page.blocks:
            cells = block.data["grid"]["cells"] if is_grid(block) else [block.data]
            count += sum(1 for cell in cells if str(cell.get("image", "")).startswith("manuscrito"))
    return count


__all__ = [
    "Images",
    "document_class",
    "emit_grid",
    "emit_image",
    "emit_paragraph",
    "emit_signatures",
    "emit_title",
    "handwriting_count",
    "has_grid",
    "is_grid",
    "is_scan",
    "marked",
    "preamble_lines",
    "table_lines",
    "text_width",
]
