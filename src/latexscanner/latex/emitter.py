"""IR -> LaTeX emitter.

Three output modes share the same IR:

- ``hybrid`` (default): semantic structure plus floats (figures/tables with
  captions) and numbered equations.
- ``semantic``: logical structure only; figures/tables are inline centered
  blocks with plain captions.
- ``faithful``: absolute positioning of every block on its original page using
  the ``textpos`` package, preserving the page layout.
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from enum import StrEnum
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from latexscanner import review
from latexscanner.ir.schema import BBox, Block, BlockSource, BlockType, Document, Page
from latexscanner.latex import forms
from latexscanner.latex.escaping import escape, strip_bullet
from latexscanner.latex.packages import build_preamble
from latexscanner.preprocess.render import (
    IMAGE_SUFFIXES,
    crop_image_region,
    render_pdf_crop,
)


class OutputMode(StrEnum):
    SEMANTIC = "semantic"
    HYBRID = "hybrid"
    FAITHFUL = "faithful"


@dataclass
class EmitResult:
    tex_path: Path
    warnings: list[str] = field(default_factory=list)
    assets: list[Path] = field(default_factory=list)
    #: What may have been read wrongly, by its position in the file.
    doubts: list[review.Doubt] = field(default_factory=list)


_SKIPPED = {BlockType.HEADER, BlockType.FOOTER, BlockType.PAGE_NUMBER}
_SPECIAL_TYPES = {BlockType.TABLE, BlockType.FIGURE}
_NUMBERED_HEADING = re.compile(r"^\d+(\.\d+)*\.?\s+\S")
_MARKDOWN_RULE = re.compile(r"^[\s|:\-]+$")


def _section_command(level: int | None) -> str:
    return {1: "section", 2: "subsection", 3: "subsubsection"}.get(level or 1, "paragraph")


def _emit_heading(block: Block) -> str:
    command = _section_command(block.level)
    # A heading that already carries its number must not be numbered again.
    star = "*" if _NUMBERED_HEADING.match(block.text.strip()) else ""
    text = escape(forms.marked(block))
    if block.style.alignment == "center" and block.source is BlockSource.OCR:
        return f"\\{command}{star or f'[{{{escape(block.text)}}}]'}{{\\centering {text}}}"
    return f"\\{command}{star}{{{text}}}"


def _emit_text(block: Block, *, bullet: bool = False) -> str:
    """Escaped text of a block, with its inline formulas when they are known."""

    text = strip_bullet(block.text)[0] if bullet else block.text
    spans = block.data.get("spans")
    if not isinstance(spans, list):
        return escape(review.mark(text, block.data.get("doubts", [])))
    commands = {"superscript": "textsuperscript", "subscript": "textsubscript"}
    out: list[str] = []
    for index, (kind, value) in enumerate(spans):
        if kind == "math":
            out.append(f"${value}$")
        elif kind in commands:
            out.append(rf"\{commands[kind]}{{{escape(value)}}}")
        else:
            if bullet and index == 0:
                value = strip_bullet(value)[0]
            left = " " if value[:1].isspace() else ""
            right = " " if value.strip() and value[-1:].isspace() else ""
            out.append(f"{left}{escape(value)}{right}")
    return " ".join("".join(out).split())


def _emit_list(items: list[Block]) -> str:
    cleaned = [strip_bullet(item.text) for item in items]
    ordered = bool(cleaned) and cleaned[0][1]
    environment = "enumerate" if ordered else "itemize"
    body = "\n".join(f"  \\item {_emit_text(item, bullet=True)}" for item in items)
    return f"\\begin{{{environment}}}\n{body}\n\\end{{{environment}}}"


def _clean_cell(value: Any) -> str:
    return " ".join(str(value).split()) if value is not None else ""


class _TableHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        if tag == "tr":
            self._row = []
        elif tag in {"td", "th"}:
            if self._row is None:
                self._row = []
            self._cell = []

    def handle_endtag(self, tag: str) -> None:
        if tag in {"td", "th"}:
            if self._row is not None and self._cell is not None:
                self._row.append(_clean_cell("".join(self._cell)))
            self._cell = None
        elif tag == "tr":
            if self._row is not None and any(cell for cell in self._row):
                self.rows.append(self._row)
            self._row = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def _parse_markdown_table(text: str) -> list[list[str]]:
    rows: list[list[str]] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if "|" not in line or _MARKDOWN_RULE.match(line):
            continue
        cells = [_clean_cell(cell) for cell in line.strip("|").split("|")]
        if any(cells):
            rows.append(cells)
    return rows


def _table_rows(block: Block) -> list[list[str]]:
    rows: list[list[str]] = []
    raw_rows = block.data.get("rows")
    if isinstance(raw_rows, list):
        for raw_row in raw_rows:
            if isinstance(raw_row, (list, tuple)):
                cells = [_clean_cell(cell) for cell in raw_row]
                if any(cells):
                    rows.append(cells)
    if not rows:
        html_data = block.data.get("html")
        if isinstance(html_data, str) and html_data.strip():
            parser = _TableHTMLParser()
            try:
                parser.feed(html_data)
            except Exception:
                parser.rows = []
            rows = parser.rows
    if not rows and block.text:
        rows = _parse_markdown_table(block.text)
    return rows


def _table_body(rows: list[list[str]], width: str = r"\linewidth") -> str:
    if not rows:
        return ""
    columns = max(len(row) for row in rows)
    if columns == 0:
        return ""
    normalized = [row + [""] * (columns - len(row)) for row in rows]
    column_spec = "".join(r">{\raggedright\arraybackslash}X" for _ in range(columns))
    lines = [rf"\begin{{tabularx}}{{{width}}}{{{column_spec}}}", r"\toprule"]
    header = normalized[0]
    lines.append(
        " & ".join(rf"\textbf{{{escape(cell)}}}" if cell else "" for cell in header) + r" \\"
    )
    if len(normalized) > 1:
        lines.append(r"\midrule")
        for row in normalized[1:]:
            lines.append(" & ".join(escape(cell) for cell in row) + r" \\")
    lines.append(r"\bottomrule")
    lines.append(r"\end{tabularx}")
    return "\n".join(lines)


def _emit_table(
    block: Block, captions: list[str], mode: OutputMode, warnings: list[str]
) -> str | None:
    rows = _table_rows(block)
    body = _table_body(rows)
    if not body:
        if block.text.strip():
            warnings.append(f"Tabla {block.id} sin celdas reconocibles; se incluye como texto.")
            return escape(block.text)
        warnings.append(f"Tabla {block.id} vacía; se omite.")
        return None
    caption = " ".join(captions) if captions else ""
    if mode is OutputMode.HYBRID:
        lines = [r"\begin{table}[htbp]", r"\centering"]
        if caption:
            lines.append(rf"\caption{{{escape(caption)}}}")
        lines.append(body)
        lines.append(r"\end{table}")
        return "\n".join(lines)
    lines = [r"\begin{center}", body, r"\end{center}"]
    if caption:
        lines.append(rf"\textit{{{escape(caption)}}}")
    return "\n".join(lines)


def _clean_latex(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    cleaned = value.strip()
    for start, end in (("$$", "$$"), ("$", "$"), (r"\[", r"\]"), (r"\(", r"\)")):
        if cleaned.startswith(start) and cleaned.endswith(end) and len(cleaned) > len(start):
            cleaned = cleaned[len(start) : len(cleaned) - len(end)].strip()
            break
    return cleaned


def _equation_number(block: Block) -> str:
    number = block.data.get("number")
    return escape(number) if isinstance(number, str) else ""


def _emit_formula(block: Block, mode: OutputMode) -> str | None:
    raw = _clean_latex(block.data.get("latex"))
    text = block.text.strip()
    if raw:
        body = raw
    elif text:
        body = rf"\text{{{escape(text)}}}"
    else:
        return None
    number = _equation_number(block)
    if number and r"\tag" not in body:
        body += rf" \tag{{{number}}}"
    environment = "equation" if mode is OutputMode.HYBRID else "equation*"
    return f"\\begin{{{environment}}}\n{body}\n\\end{{{environment}}}"


def _bbox_distance(a: BBox | None, b: BBox | None) -> float:
    if a is None or b is None:
        return float("inf")
    dx = max(0.0, a.x0 - b.x1, b.x0 - a.x1)
    dy = max(0.0, a.y0 - b.y1, b.y0 - a.y1)
    return math.hypot(dx, dy)


def _attach_captions(
    page_blocks: list[Block],
) -> tuple[dict[str, list[str]], set[str]]:
    specials = [block for block in page_blocks if block.type in _SPECIAL_TYPES]
    attached: dict[str, list[str]] = {}
    consumed: set[str] = set()
    for block in page_blocks:
        if block.type is not BlockType.CAPTION or not block.text.strip():
            continue
        best: Block | None = None
        best_distance = 90.0
        for special in specials:
            distance = _bbox_distance(block.bbox, special.bbox)
            if distance < best_distance:
                best_distance = distance
                best = special
        if best is not None:
            attached.setdefault(best.id, []).append(block.text.strip())
            consumed.add(block.id)
    return attached, consumed


def _relative_latex_path(path: Path, out_dir: Path) -> str:
    try:
        relative = path.resolve().relative_to(out_dir.resolve())
    except ValueError:
        relative = Path(os.path.relpath(path.resolve(), out_dir.resolve()))
    return relative.as_posix()


def _figure_width(block: Block, page: Page) -> str:
    fraction = 0.8
    if block.bbox is not None and page.width > 0:
        content_width = max(page.width * 0.76, 1.0)
        fraction = max(0.25, min(0.95, block.bbox.width / content_width))
    return f"{fraction:.2f}\\linewidth"


def _ensure_figure_image(
    document: Document,
    page: Page,
    block: Block,
    *,
    assets_dir: Path,
    out_dir: Path,
    counter: int,
) -> Path | None:
    existing = block.data.get("image")
    if isinstance(existing, str) and existing:
        candidate = assets_dir / existing
        if candidate.is_file():
            return candidate
        direct = Path(existing)
        if direct.is_file():
            assets_dir.mkdir(parents=True, exist_ok=True)
            target = assets_dir / direct.name
            if not target.exists():
                target.write_bytes(direct.read_bytes())
            return target
        local = out_dir / existing
        if local.is_file():
            return local

    source = Path(document.source_path) if document.source_path else None
    if source is None or not source.is_file() or block.bbox is None:
        return None
    suffix = source.suffix.lower()
    if suffix != ".pdf" and suffix not in IMAGE_SUFFIXES:
        return None
    assets_dir.mkdir(parents=True, exist_ok=True)
    target = assets_dir / f"figure-p{page.index + 1}-{counter}.png"
    if not target.exists():
        try:
            if suffix == ".pdf":
                image = render_pdf_crop(source, page.index, block.bbox, dpi=200, padding=0.0)
            else:
                image = crop_image_region(
                    source,
                    block.bbox,
                    page_width=page.width,
                    page_height=page.height,
                    padding=0.0,
                )
            image.save(target)
        except Exception:
            return None
    return target


def _emit_figure(
    document: Document,
    page: Page,
    block: Block,
    captions: list[str],
    mode: OutputMode,
    *,
    assets_dir: Path,
    out_dir: Path,
    counter: int,
    warnings: list[str],
) -> tuple[str | None, Path | None]:
    image = _ensure_figure_image(
        document,
        page,
        block,
        assets_dir=assets_dir,
        out_dir=out_dir,
        counter=counter,
    )
    if image is None:
        warnings.append(f"Figura {block.id} sin imagen disponible; se omite.")
        return None, None
    path = _relative_latex_path(image, out_dir)
    include = rf"\includegraphics[width={_figure_width(block, page)},keepaspectratio]{{{path}}}"
    caption = " ".join(captions) if captions else ""
    if mode is OutputMode.HYBRID:
        lines = [r"\begin{figure}[htbp]", r"\centering", include]
        if caption:
            lines.append(rf"\caption{{{escape(caption)}}}")
        lines.append(r"\end{figure}")
        return "\n".join(lines), image
    lines = [r"\begin{center}", include, r"\end{center}"]
    if caption:
        lines.append(rf"\textit{{{escape(caption)}}}")
    return "\n".join(lines), image


_RULE = r"\noindent\rule{\linewidth}{0.4pt}"


def _emit_scanned(block: Block, images: forms.Images, width: float) -> str:
    """LaTeX of the elements that only the analysis of a scan produces."""

    if forms.is_grid(block):
        return forms.emit_grid(block, images, width)
    if "signatures" in block.data:
        return forms.emit_signatures(block, images, width)
    if block.data.get("inline"):
        return forms.emit_image(block, images, width)
    return ""


def _emit_structured(
    document: Document,
    mode: OutputMode,
    *,
    out_dir: Path,
    assets_dir: Path,
    warnings: list[str],
) -> tuple[list[str], list[Path]]:
    first_title: Block | None = None
    for page in document.pages:
        for block in sorted(page.blocks, key=lambda item: item.reading_order):
            if block.type is BlockType.TITLE:
                first_title = block
                break
        if first_title is not None:
            break

    title = first_title.text if first_title is not None else document.metadata.title
    title_block = [
        block
        for page in document.pages[:1]
        for block in page.blocks
        if first_title is not None and block.data.get("role") in {"author", "date"}
    ]
    authors = [block.text for block in title_block if block.data["role"] == "author"]
    if not authors and document.metadata.author:
        authors = [document.metadata.author]
    date = " ".join(block.text for block in title_block if block.data["role"] == "date")
    scan = forms.is_scan(document)
    # A form or a letter has a heading, not the cover of an article.
    with_title = bool(title or authors) and not (scan and not authors)
    images = forms.Images(assets_dir, _relative_latex_path(assets_dir, out_dir))
    width = forms.text_width(document) if scan else 0.0
    levels = sorted(
        {b.level or 1 for p in document.pages for b in p.blocks if b.type is BlockType.SECTION}
    )

    body: list[str] = []
    assets: list[Path] = []
    list_buffer: list[Block] = []
    figure_counter = 0

    def flush_list() -> None:
        if list_buffer:
            body.append(_emit_list(list_buffer))
            list_buffer.clear()

    for page in document.pages:
        page_blocks = sorted(page.blocks, key=lambda item: item.reading_order)
        attached, consumed = _attach_captions(page_blocks)
        for block in page_blocks:
            if block.type in _SKIPPED:
                continue
            if block is first_title and scan and not with_title:
                flush_list()
                body.append(forms.emit_title(block))
                if block.data.get("rule_below"):
                    body.append(_RULE)
                continue
            if block is first_title or any(block is item for item in title_block):
                continue
            if block.type is BlockType.CAPTION and block.id in consumed:
                continue
            if block.type is BlockType.LIST_ITEM:
                list_buffer.append(block)
                continue
            flush_list()

            special = _emit_scanned(block, images, width)
            if special:
                body.append(special)
            elif block.type is BlockType.TABLE:
                emitted = _emit_table(block, attached.get(block.id, []), mode, warnings)
                if emitted:
                    body.append(emitted)
            elif block.type is BlockType.FIGURE:
                figure_counter += 1
                emitted_figure, asset = _emit_figure(
                    document,
                    page,
                    block,
                    attached.get(block.id, []),
                    mode,
                    assets_dir=assets_dir,
                    out_dir=out_dir,
                    counter=figure_counter,
                    warnings=warnings,
                )
                if emitted_figure:
                    body.append(emitted_figure)
                if asset is not None:
                    assets.append(asset)
            elif block.type is BlockType.FORMULA:
                emitted_formula = _emit_formula(block, mode)
                if emitted_formula:
                    body.append(emitted_formula)
            elif block.type in {BlockType.TITLE, BlockType.SECTION}:
                if block.text.strip():
                    if scan and block.type is BlockType.SECTION:
                        level = levels.index(block.level or 1) + 1
                        block = block.model_copy(update={"level": level})
                    body.append(_emit_heading(block))
            elif block.text.strip():
                if block.type is BlockType.CAPTION:
                    body.append(rf"\textit{{{escape(block.text)}}}")
                else:
                    text = _emit_text(block)
                    body.append(forms.emit_paragraph(block, text) if scan else text)
            if scan and block.data.get("rule_below"):
                body.append(_RULE)

    flush_list()
    assets.extend(images.used)
    if written := forms.handwriting_count(document):
        warnings.append(
            f"{written} textos manuscritos se conservaron como imagen: su lectura automática "
            "no es fiable y queda solo como comentario en el .tex."
        )
    preamble = build_preamble(
        document, title=title, authors=authors, date=date, with_title=with_title
    )
    parts = [preamble, r"\begin{document}"]
    if with_title:
        parts.append(r"\maketitle")
    parts.extend(body)
    if r"\pageref*{LastPage}" in preamble:
        parts.append(r"\label{LastPage}")
    parts.append(r"\end{document}")
    return parts, assets


def _estimate_font_size(block: Block) -> float:
    if block.style.font_size and block.style.font_size > 0:
        return float(block.style.font_size)
    if block.bbox is not None and block.bbox.height > 0:
        return max(6.0, min(block.bbox.height * 0.8, 48.0))
    return 11.0


def _faithful_formula(block: Block) -> str | None:
    raw = _clean_latex(block.data.get("latex"))
    number = _equation_number(block)
    suffix = rf"\qquad ({number})" if number else ""
    if raw:
        return rf"$\displaystyle {raw}${suffix}"
    if block.text.strip():
        return rf"$\text{{{escape(block.text)}}}${suffix}"
    return None


def _emit_faithful(
    document: Document,
    *,
    out_dir: Path,
    assets_dir: Path,
    warnings: list[str],
) -> tuple[list[str], list[Path]]:
    body: list[str] = []
    assets: list[Path] = []
    figure_counter = 0
    images = forms.Images(assets_dir, _relative_latex_path(assets_dir, out_dir))

    for page_index, page in enumerate(document.pages):
        if page.width <= 0 or page.height <= 0:
            continue
        page_blocks = sorted(page.blocks, key=lambda item: item.reading_order)
        for block in page_blocks:
            bbox = block.bbox
            if bbox is None or bbox.width <= 0 or bbox.height <= 0:
                continue
            special = _emit_scanned(block, images, bbox.width)
            if special:
                content = special
            elif block.type is BlockType.TABLE:
                body_rows = _table_rows(block)
                content = _table_body(body_rows)
                if not content and block.text.strip():
                    content = escape(block.text)
            elif block.type is BlockType.FIGURE:
                figure_counter += 1
                image = _ensure_figure_image(
                    document,
                    page,
                    block,
                    assets_dir=assets_dir,
                    out_dir=out_dir,
                    counter=figure_counter,
                )
                if image is None:
                    warnings.append(f"Figura {block.id} sin imagen disponible; se omite.")
                    continue
                assets.append(image)
                path = _relative_latex_path(image, out_dir)
                content = rf"\includegraphics[width=\linewidth,keepaspectratio]{{{path}}}"
            elif block.type is BlockType.FORMULA:
                formula = _faithful_formula(block)
                if formula is None:
                    continue
                content = formula
            else:
                text = block.text.strip()
                if not text:
                    continue
                escaped = escape(forms.marked(block).strip())
                if block.type in {BlockType.TITLE, BlockType.SECTION}:
                    content = rf"\textbf{{{escaped}}}"
                elif block.type is BlockType.CAPTION:
                    content = rf"\textit{{{escaped}}}"
                else:
                    content = _emit_text(block)
            if not content:
                continue

            width_grid = max(10, round(bbox.width / page.width * 1000))
            if block.type not in _SPECIAL_TYPES:
                width_grid += 8
            x_grid = max(0, round(bbox.x0 / page.width * 1000))
            y_grid = max(0, round(bbox.y0 / page.height * 1000))
            if block.type not in _SPECIAL_TYPES:
                size = _estimate_font_size(block)
                leading = max(size * 1.2, size + 1.0)
                if block.source is BlockSource.OCR and bbox.height < 1.8 * size:
                    # The size read from a scan is approximate: never wrap a single line.
                    place = {"center": "c", "right": "r"}.get(block.style.alignment or "", "l")
                    content = rf"\makebox[\linewidth][{place}]{{{content}}}"
                content = rf"\fontsize{{{size:.1f}bp}}{{{leading:.1f}bp}}\selectfont {content}"
            body.append(
                f"\\begin{{textblock}}{{{width_grid}}}({x_grid},{y_grid})\n"
                f"{content}\n"
                r"\end{textblock}"
            )
        if page_index < len(document.pages) - 1:
            body.append(r"\null\clearpage")

    assets.extend(images.used)
    preamble = build_preamble(document, title=None, with_title=False, faithful=True)
    parts = [preamble, r"\begin{document}", *body, r"\end{document}"]
    return parts, assets


def emit(
    document: Document,
    out_dir: Path,
    mode: OutputMode = OutputMode.HYBRID,
    *,
    assets_dir: Path | None = None,
) -> EmitResult:
    """Write ``main.tex`` (and cropped figures under ``assets/``) into ``out_dir``."""

    out_dir = Path(out_dir)
    assets_root = Path(assets_dir) if assets_dir is not None else out_dir / "assets"
    warnings: list[str] = []
    review.annotate(document)

    if mode is OutputMode.FAITHFUL:
        parts, assets = _emit_faithful(
            document, out_dir=out_dir, assets_dir=assets_root, warnings=warnings
        )
    else:
        parts, assets = _emit_structured(
            document,
            mode,
            out_dir=out_dir,
            assets_dir=assets_root,
            warnings=warnings,
        )

    content, doubts = review.extract("\n\n".join(part for part in parts if part) + "\n")
    for doubt in doubts:
        doubt.suggestion = escape(doubt.suggestion) if doubt.suggestion else None
    out_dir.mkdir(parents=True, exist_ok=True)
    tex_path = out_dir / "main.tex"
    tex_path.write_text(content, encoding="utf-8")
    return EmitResult(tex_path=tex_path, warnings=warnings, assets=assets, doubts=doubts)
