"""Digital-PDF extraction: text layer, ruled tables and embedded figures -> IR.

Scanned PDFs (no text layer) are rejected here and routed to OCR/Docling.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from statistics import mode
from typing import Any

import pdfplumber

from latexscanner.errors import ProcessingCancelledError, UnsupportedDocumentError
from latexscanner.ingest.classify import detect_doc_type, detect_language, is_digital
from latexscanner.ingest.furniture import mark_page_furniture
from latexscanner.ingest.math_text import (
    WORD_GAP,
    Glyph,
    Rule,
    Span,
    decode_symbol,
    formula_latex,
    inline_spans,
    join_glyphs,
    merge_negations,
)
from latexscanner.ir.reading_order import layout_order
from latexscanner.ir.schema import (
    BBox,
    Block,
    BlockSource,
    BlockType,
    DocType,
    Document,
    DocumentMetadata,
    Page,
    TextStyle,
)
from latexscanner.progress import RunContext

_CAPTION_RE = re.compile(
    r"^(figura|figure|fig\.|tabla|table|cuadro|gr[aá]fico|chart)\s+[0-9]+[a-z]?\b",
    re.IGNORECASE,
)
_EQUATION_NUMBER_RE = re.compile(r"^\((\d+(?:\.\d+)*[a-z]?)\)$")
_DATE_RE = re.compile(
    r"\b(1[89]|20)\d{2}\b.*|\b\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b",
)
_MATH_FONT_MARKERS = ("cmmi", "cmsy", "cmex", "msbm", "symbol", "mtmi", "mtsy", "stix", "math")
_RELATIONS = ("=", "<", ">", r"\leq", r"\geq", r"\approx", r"\sim", r"\equiv")
_MATH_SYMBOLS = "=+-*/^_()∑∫√≤≥≠≈∞"


@dataclass
class _Line:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    size: float
    fontname: str
    bold: bool
    italic: bool
    glyphs: list[Glyph] = field(default_factory=list)
    #: Printed number of a display equation, e.g. ``2.1``.
    equation_number: str | None = None
    #: LaTeX of a formula rebuilt from several rows (fractions, limits...).
    latex: str | None = None
    #: Row of a formula that was not understood as a whole.
    partial_formula: bool = False
    #: Text and inline formulas of a paragraph.
    spans: list[Span] = field(default_factory=list)

    @property
    def bbox(self) -> BBox:
        return BBox(x0=self.x0, y0=self.top, x1=self.x1, y1=self.bottom)


def _to_chars(raw: list[dict[str, Any]]) -> list[Glyph]:
    chars: list[Glyph] = []
    for item in raw:
        text = item.get("text") or ""
        if not text:
            continue
        fontname = str(item.get("fontname") or "")
        matrix = item.get("matrix")
        baseline = None
        if matrix and not matrix[1] and not matrix[2] and item.get("y1") is not None:
            baseline = float(item["top"]) + float(item["y1"]) - float(matrix[5])
        chars.append(
            Glyph(
                text=decode_symbol(text, fontname),
                x0=float(item["x0"]),
                x1=float(item["x1"]),
                top=float(item["top"]),
                bottom=float(item["bottom"]),
                size=float(item["size"]),
                fontname=fontname,
                baseline=baseline,
            )
        )
    return merge_negations(chars)


def _line_from_chars(chars: list[Glyph]) -> _Line:
    text = join_glyphs(chars)
    fontname = mode(char.fontname for char in chars)
    size = mode(round(char.size, 1) for char in chars)
    lowered = fontname.lower()
    return _Line(
        text=text,
        x0=min(char.x0 for char in chars),
        x1=max(char.x1 for char in chars),
        top=min(char.top for char in chars),
        bottom=max(char.bottom for char in chars),
        size=float(size),
        fontname=fontname,
        bold="bold" in lowered or "black" in lowered,
        italic="italic" in lowered or "oblique" in lowered,
        glyphs=chars,
    )


def _group_lines(chars: list[Glyph]) -> list[_Line]:
    """Group characters into line fragments, splitting at wide vertical gutters."""

    if not chars:
        return []

    chars.sort(key=lambda char: (round(char.top, 1), char.x0))
    rows: list[list[Glyph]] = []

    for char in chars:
        for row in rows:
            # The largest glyph marks the line; scripts sit above or below it.
            reference = max(row, key=lambda item: item.size)
            tolerance = max(reference.size, char.size) * 0.45
            if abs(reference.top - char.top) <= tolerance:
                row.append(char)
                break
        else:
            rows.append([char])

    lines: list[_Line] = []
    for row in rows:
        row.sort(key=lambda char: char.x0)
        fragment: list[Glyph] = [row[0]]
        for previous, char in pairwise(row):
            limit = max(12.0, max(previous.size, char.size) * 1.5)
            if char.x0 - previous.x1 > limit:
                lines.append(_line_from_chars(fragment))
                fragment = []
            fragment.append(char)
        lines.append(_line_from_chars(fragment))

    lines.sort(key=lambda line: (line.top, line.x0))
    return lines


def _looks_like_formula(line: _Line, page_width: float) -> bool:
    """Heuristic for a display formula in a born-digital PDF."""

    if line.latex:
        return True
    text = line.text.strip()
    if not text or len(text) > 120:
        return False
    lowered = line.fontname.lower()
    if any(marker in lowered for marker in _MATH_FONT_MARKERS) and any(
        symbol in text for symbol in _MATH_SYMBOLS
    ):
        return True
    if "=" not in text and not any(symbol in text for symbol in "∑∫√≤≥≠≈∞"):
        return False
    if len(text) > 80 or text.endswith("."):
        return False
    words = re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{3,}", text)
    if len(words) > 3:
        return False
    center = (line.x0 + line.x1) / 2.0
    return abs(center - page_width / 2.0) <= page_width * 0.18


def _horizontal_rules(page: Any, tables: list[tuple[float, float, float, float]]) -> list[Rule]:
    """Short thin strokes outside tables: candidates to fraction bars and roots."""

    rules: list[Rule] = []
    for item in [*(page.lines or []), *(page.rects or [])]:
        x0, x1 = float(item["x0"]), float(item["x1"])
        top, bottom = float(item["top"]), float(item["bottom"])
        y = (top + bottom) / 2
        if (
            bottom - top <= 1.5
            and 2 <= x1 - x0 <= float(page.width) * 0.7
            and not any(t[0] <= x0 and x1 <= t[2] and t[1] - 1 <= y <= t[3] + 1 for t in tables)
        ):
            rules.append(Rule(x0, x1, y))
    return rules


def _vertical_extent(line: _Line) -> tuple[float, float]:
    """Top and bottom counting large symbols, whose boxes in the PDF are too short."""

    return (
        min(glyph.base if glyph.is_extension else glyph.top for glyph in line.glyphs),
        max(
            glyph.base + 1.4 * glyph.size if glyph.is_extension else glyph.bottom
            for glyph in line.glyphs
        ),
    )


def _is_prose(line: _Line) -> bool:
    return len(re.findall(r"[^\W\d_]{3,}", line.text)) >= 3


def _formula_line(glyphs: list[Glyph], rules: list[Rule]) -> _Line | None:
    latex = formula_latex(glyphs, rules)
    if latex is None:
        return None
    line = _line_from_chars(sorted(glyphs, key=lambda glyph: glyph.x0))
    line.text = line.latex = latex
    line.size = max(glyph.size for glyph in glyphs)
    line.top, line.bottom = _vertical_extent(line)
    return line


def _formula_rows(glyphs: list[Glyph], rules: list[Rule]) -> list[_Line] | None:
    """One formula, or one per row when several aligned equations are stacked."""

    whole = _formula_line(glyphs, rules)
    if whole is not None:
        return [whole]

    # A fraction bar keeps its numerator and denominator in the same row.
    size = max(glyph.size for glyph in glyphs)
    spans = [(rule.y - 0.6 * size, rule.y + 0.6 * size) for rule in rules]
    spans += [(glyph.base - 0.7 * glyph.size, glyph.base) for glyph in glyphs]
    rows: list[list[float]] = []
    for top, bottom in sorted(spans):
        if rows and top <= rows[-1][1]:
            rows[-1][1] = max(rows[-1][1], bottom)
        else:
            rows.append([top, bottom])
    if len(rows) < 2:
        return None
    formulas: list[_Line] = []
    for top, bottom in rows:
        line = _formula_line(
            [glyph for glyph in glyphs if top <= glyph.base <= bottom],
            [rule for rule in rules if top <= rule.y <= bottom],
        )
        if line is None or not any(sign in line.text for sign in _RELATIONS):
            return None
        formulas.append(line)
    return formulas


def _join_display_math(lines: list[_Line], rules: list[Rule]) -> list[_Line]:
    """Replace the rows of each two-dimensional formula by a single line.

    Regions grow from a fraction bar, a root or a large symbol. When the result
    is not fully understood the original rows are kept.
    """

    seeds: list[tuple[float, float, float, float]] = [
        (rule.x0, rule.x1, rule.y - 3, rule.y + 3) for rule in rules
    ]
    for line in lines:
        if any(glyph.is_extension for glyph in line.glyphs):
            seeds.append((line.x0, line.x1, *_vertical_extent(line)))

    for x0, x1, top, bottom in seeds:
        members: list[_Line] = []
        inline = False
        grown = True
        while grown and not inline:
            grown = False
            for line in lines:
                if line.latex or any(line is member for member in members):
                    continue
                line_top, line_bottom = _vertical_extent(line)
                margin = 0.25 * line.size
                if (
                    line_top > bottom + margin
                    or line_bottom < top - margin
                    or line.x0 > x1 + 2 * line.size
                    or line.x1 < x0 - 2 * line.size
                ):
                    continue
                if _is_prose(line):
                    # A formula inside a paragraph: leave the text alone.
                    middle = (line.top + line.bottom) / 2
                    if top <= middle <= bottom:
                        inline = True
                        break
                    continue
                members.append(line)
                x0, x1 = min(x0, line.x0), max(x1, line.x1)
                top, bottom = min(top, line_top), max(bottom, line_bottom)
                grown = True
        if inline or not members:
            continue
        glyphs = [glyph for member in members for glyph in member.glyphs]
        inner = [rule for rule in rules if x0 <= rule.x0 < x1 and top <= rule.y <= bottom]
        formulas = _formula_rows(glyphs, inner)
        if formulas is None:
            for member in members:
                member.partial_formula = True
            continue
        lines = [line for line in lines if not any(line is member for member in members)]
        lines.extend(formulas)
    return sorted(lines, key=lambda line: (line.top, line.x0))


def _absorb_inline_rows(lines: list[_Line]) -> list[_Line]:
    """Return to their paragraph the limits and fraction parts set beside its line."""

    prose = [line for line in lines if _is_prose(line)]
    kept: list[_Line] = []
    for line in lines:
        symbols = all(glyph.is_extension for glyph in line.glyphs)
        middle = (line.top + line.bottom) / 2
        if symbols:
            middle = line.glyphs[0].middle
        hosts = [
            host
            for host in prose
            if host is not line
            and (symbols or all(glyph.size < host.size * 0.85 for glyph in line.glyphs))
            and host.top - 0.2 * host.size <= middle <= host.bottom + 0.35 * host.size
            and host.x0 <= line.x0
            and line.x1 <= host.x1 + host.size
        ]
        if not hosts:
            kept.append(line)
            continue
        host = min(hosts, key=lambda item: abs((item.top + item.bottom) / 2 - middle))
        host.glyphs = sorted([*host.glyphs, *line.glyphs], key=lambda glyph: glyph.x0)
        host.text = join_glyphs(host.glyphs)
    return kept


def _attach_equation_numbers(lines: list[_Line], page_width: float) -> list[_Line]:
    """Move numbers such as ``(2.1)`` from the margin into their equation."""

    kept: list[_Line] = []
    for line in lines:
        match = _EQUATION_NUMBER_RE.match(line.text.strip())
        equation = None
        if match and line.x0 > page_width / 2:
            middle = (line.top + line.bottom) / 2
            equation = next(
                (
                    other
                    for other in lines
                    if other.x1 < line.x0
                    and other.top <= middle <= other.bottom
                    and _looks_like_formula(other, page_width)
                ),
                None,
            )
        if match and equation is not None:
            equation.equation_number = match.group(1)
        else:
            kept.append(line)
    return kept


def _is_caption(text: str, line: _Line, special_boxes: list[BBox]) -> bool:
    if not special_boxes or len(text) > 250 or not _CAPTION_RE.match(text):
        return False
    for box in special_boxes:
        if line.top >= box.y1 - 2:
            gap = line.top - box.y1
        elif line.bottom <= box.y0 + 2:
            gap = box.y0 - line.bottom
        else:
            gap = 0.0
        if gap <= 72:
            return True
    return False


def _try_merge(previous: _Line, line: _Line, page_width: float) -> _Line | None:
    """Merge two adjacent line fragments when they belong to the same paragraph."""

    if starts_block(line.text) or starts_block(previous.text):
        return None
    if _CAPTION_RE.match(line.text.strip()) or _CAPTION_RE.match(previous.text.strip()):
        return None
    if _looks_like_formula(line, page_width) or _looks_like_formula(previous, page_width):
        return None
    if abs(previous.size - line.size) >= 0.6:
        return None
    vertical_gap = line.top - previous.bottom
    if vertical_gap > previous.size * 0.9:
        return None
    if line.top < previous.top - previous.size * 0.5:
        return None
    overlap = min(previous.x1, line.x1) - max(previous.x0, line.x0)
    min_width = max(min(previous.x1 - previous.x0, line.x1 - line.x0), 1.0)
    if overlap < 0.25 * min_width:
        return None
    joiner = "" if previous.text.endswith("-") and not previous.text.endswith("--") else " "
    return _Line(
        text=previous.text + joiner + line.text.lstrip(),
        x0=min(previous.x0, line.x0),
        x1=max(previous.x1, line.x1),
        top=previous.top,
        bottom=max(previous.bottom, line.bottom),
        size=previous.size,
        fontname=previous.fontname,
        bold=previous.bold,
        italic=previous.italic,
        spans=[*previous.spans, ("text", joiner), *line.spans],
    )


def starts_block(text: str) -> bool:
    """Whether a line looks like the start of a list item."""

    stripped = text.lstrip()
    if not stripped:
        return False
    if stripped[0] in "\u2022\u00b7\u25e6\u25aa\u25ab\u2013\u2014*-":
        return True
    return stripped[:1].isdigit() and stripped[1:3] in {". ", ") ", ".", ")"}


def _body_size(lines: list[_Line]) -> float:
    if not lines:
        return 11.0
    weights: dict[float, int] = {}
    for line in lines:
        weights[round(line.size, 1)] = weights.get(round(line.size, 1), 0) + len(line.text)
    return max(weights.items(), key=lambda item: item[1])[0]


def _heading_levels(lines: list[_Line], body: float, page_index: int) -> list[float]:
    sizes: set[float] = set()
    for line in lines:
        if len(line.text.strip()) > 120:
            continue
        size = round(line.size, 1)
        # The largest text on the first page is the document title, not a
        # heading: it must not consume heading level 1.
        if page_index == 0 and size >= body * 1.6:
            continue
        if size >= body * 1.15:
            sizes.add(size)
    return sorted(sizes, reverse=True)


def _classify_line(
    line: _Line,
    *,
    body: float,
    levels: list[float],
    page_index: int,
    page_height: float,
    page_width: float,
    special_boxes: list[BBox],
) -> tuple[BlockType, int | None]:
    text = line.text.strip()
    at_top = line.top < page_height * 0.05
    at_bottom = line.bottom > page_height * 0.95

    if at_top and len(text) <= 80:
        return BlockType.HEADER, None
    if at_bottom and len(text) <= 80:
        return BlockType.PAGE_NUMBER if text.replace(" ", "").isdigit() else BlockType.FOOTER, None
    if _is_caption(text, line, special_boxes):
        return BlockType.CAPTION, None

    size = round(line.size, 1)
    if size >= body * 1.6 and len(text) <= 120:
        return (BlockType.TITLE if page_index == 0 else BlockType.SECTION), 1
    is_formula = _looks_like_formula(line, page_width)
    # Display formulas are often set larger than the body; only bold ones are headings.
    if size >= body * 1.15 and size in levels and (line.bold or not is_formula):
        level = min(levels.index(size) + 1, 3)
        return BlockType.SECTION, level
    if is_formula:
        return BlockType.FORMULA, None
    if starts_block(text):
        return BlockType.LIST_ITEM, None
    return BlockType.PARAGRAPH, None


def _clean_text(text: str) -> str:
    return " ".join(text.split())


def _extract_tables(
    page: Any, width: float, height: float
) -> tuple[list[Block], list[tuple[float, float, float, float]]]:
    blocks: list[Block] = []
    bboxes: list[tuple[float, float, float, float]] = []
    try:
        tables = page.find_tables()
    except Exception:
        tables = []
    for table in tables:
        try:
            raw_rows = table.extract(x_tolerance_ratio=WORD_GAP)
            raw_bbox = table.bbox
        except Exception:
            continue
        rows: list[list[str]] = []
        for raw_row in raw_rows:
            cells = [_clean_text(str(cell)) if cell is not None else "" for cell in raw_row]
            if any(cells):
                rows.append(cells)
        if not rows or max(len(row) for row in rows) < 2:
            continue
        x0, top, x1, bottom = (float(value) for value in raw_bbox)
        x0, x1 = sorted((max(0.0, x0), min(width, x1)))
        top, bottom = sorted((max(0.0, top), min(height, bottom)))
        if x1 <= x0 or bottom <= top:
            continue
        text = " ".join(cell for row in rows for cell in row if cell)
        blocks.append(
            Block(
                id="",
                type=BlockType.TABLE,
                text=text,
                bbox=BBox(x0=x0, y0=top, x1=x1, y1=bottom),
                source=BlockSource.DIGITAL,
                data={"rows": rows},
            )
        )
        bboxes.append((x0, top, x1, bottom))
    return blocks, bboxes


def _extract_figures(page: Any, page_index: int, width: float, height: float) -> list[Block]:
    blocks: list[Block] = []
    seen: set[tuple[float, float, float, float]] = set()
    for raw in getattr(page, "images", []) or []:
        try:
            x0 = float(raw.get("x0", 0.0))
            x1 = float(raw.get("x1", 0.0))
            top = float(raw.get("top", raw.get("y0", 0.0)))
            bottom = float(raw.get("bottom", raw.get("y1", 0.0)))
        except (TypeError, ValueError):
            continue
        x0, x1 = sorted((max(0.0, x0), min(width, x1)))
        top, bottom = sorted((max(0.0, top), min(height, bottom)))
        if x1 - x0 < 4 or bottom - top < 4:
            continue
        key = (round(x0, 1), round(top, 1), round(x1, 1), round(bottom, 1))
        if key in seen:
            continue
        seen.add(key)
        blocks.append(
            Block(
                id="",
                type=BlockType.FIGURE,
                text="",
                bbox=BBox(x0=x0, y0=top, x1=x1, y1=bottom),
                source=BlockSource.DIGITAL,
                data={"page": page_index},
            )
        )
    return blocks


def _inside_table(char: Glyph, table_bboxes: list[tuple[float, float, float, float]]) -> bool:
    cx = (char.x0 + char.x1) / 2.0
    cy = (char.top + char.bottom) / 2.0
    return any(
        x0 - 0.5 <= cx <= x1 + 0.5 and y0 - 0.5 <= cy <= y1 + 0.5 for x0, y0, x1, y1 in table_bboxes
    )


def _extract_page(page: Any, index: int) -> tuple[Page, int]:
    width = float(page.width)
    height = float(page.height)
    raw_chars = page.chars or []

    tables, table_bboxes = _extract_tables(page, width, height)
    figures = _extract_figures(page, index, width, height)
    remaining = [char for char in _to_chars(raw_chars) if not _inside_table(char, table_bboxes)]
    rules = _horizontal_rules(page, table_bboxes)
    rows = _absorb_inline_rows(_join_display_math(_group_lines(remaining), rules))
    lines = _attach_equation_numbers(rows, width)
    for line in lines:
        near = [r for r in rules if line.top - 2 <= r.y <= line.bottom + 2]
        line.spans = inline_spans(line.glyphs, line.size, near)

    items: list[_Line | Block] = [*lines, *tables, *figures]
    ordered = layout_order(items, lambda item: item.bbox)

    merged_items: list[_Line | Block] = []
    for item in ordered:
        if isinstance(item, Block):
            merged_items.append(item)
            continue
        if merged_items and isinstance(merged_items[-1], _Line):
            merged = _try_merge(merged_items[-1], item, width)
            if merged is not None:
                merged_items[-1] = merged
                continue
        merged_items.append(item)

    merged_lines = [item for item in merged_items if isinstance(item, _Line)]
    body = _body_size(merged_lines)
    levels = _heading_levels(merged_lines, body, index)
    special_boxes = [
        item.bbox for item in merged_items if isinstance(item, Block) and item.bbox is not None
    ]

    blocks: list[Block] = []
    sequence = 0
    for item in merged_items:
        if isinstance(item, Block):
            sequence += 1
            item.id = f"p{index + 1}-b{sequence}"
            item.reading_order = sequence - 1
            blocks.append(item)
            continue
        text = _clean_text(item.text)
        if not text:
            continue
        block_type, level = _classify_line(
            item,
            body=body,
            levels=levels,
            page_index=index,
            page_height=height,
            page_width=width,
            special_boxes=special_boxes,
        )
        data: dict[str, Any] = {}
        if block_type is BlockType.FORMULA:
            latex = item.latex
            if latex is None and not item.partial_formula:
                latex = formula_latex(item.glyphs)
            if latex:
                data["latex"] = latex
            if item.equation_number:
                data["number"] = item.equation_number
        elif block_type in {BlockType.PARAGRAPH, BlockType.LIST_ITEM} and any(
            kind != "text" for kind, _ in item.spans
        ):
            data["spans"] = [list(span) for span in item.spans]
        sequence += 1
        blocks.append(
            Block(
                id=f"p{index + 1}-b{sequence}",
                type=block_type,
                text=text,
                bbox=item.bbox,
                level=level,
                style=TextStyle(
                    font_name=item.fontname,
                    font_size=item.size,
                    bold=item.bold,
                    italic=item.italic,
                    monospace="courier" in item.fontname.lower(),
                ),
                reading_order=sequence - 1,
                source=BlockSource.DIGITAL,
                data=data,
            )
        )

    extracted = Page(index=index, width=width, height=height, blocks=blocks)
    if index == 0:
        _mark_title_block(extracted)
    return extracted, len(raw_chars)


def _mark_title_block(page: Page) -> None:
    """Tag the centered author and date lines printed under a centered title.

    They are set larger than the body, so they would otherwise become sections.
    """

    start = next((i for i, b in enumerate(page.blocks) if b.type is BlockType.TITLE), None)
    if start is None:
        return

    def centered(block: Block) -> bool:
        box = block.bbox
        return box is not None and abs((box.x0 + box.x1) - page.width) <= page.width * 0.06

    if not centered(page.blocks[start]):
        return
    for block in page.blocks[start + 1 :]:
        text = block.text
        if (
            block.type not in {BlockType.SECTION, BlockType.PARAGRAPH}
            or block.style.bold
            or not centered(block)
            or block.bbox is None
            or block.bbox.width > page.width * 0.6
            or len(text) > 120
            or text.endswith((".", ":"))
        ):
            return
        block.type = BlockType.PARAGRAPH
        block.level = None
        is_date = len(text) <= 40 and _DATE_RE.search(text) is not None
        block.data["role"] = "date" if is_date else "author"


_PLACEHOLDER_METADATA = {"untitled", "anonymous", "unknown", "none", "sin t\u00edtulo"}


def _meta_value(metadata: dict[str, Any], key: str) -> str | None:
    value = metadata.get(key)
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in _PLACEHOLDER_METADATA:
        return None
    return text


def probe(path: Path) -> list[int]:
    """Return the number of text-layer characters per page (fast check)."""

    with pdfplumber.open(path) as pdf:
        return [len(page.chars or []) for page in pdf.pages]


def extract(path: Path, *, context: RunContext | None = None) -> Document:
    """Extract a fully digital PDF into the IR.

    When ``context`` is provided, pages already present in
    ``context.completed_pages`` are reused (resume) and new pages are reported
    through ``context.page_done`` so the caller can checkpoint them.
    """

    completed = list(context.completed_pages) if context is not None else []
    with pdfplumber.open(path) as pdf:
        metadata = pdf.metadata or {}
        total = len(pdf.pages)
        if context is not None:
            context.total_pages = total
            if len(completed) > total:
                completed = []
            detail = (
                f"Extrayendo capa de texto: página {min(len(completed) + 1, total)} de {total}"
                if total
                else "Extrayendo capa de texto…"
            )
            context.report("extract", len(completed), total, detail)
        pages: list[Page] = list(completed)
        chars_per_page: list[int] = []
        if context is not None:
            saved_chars = context.state.get("chars_per_page")
            if isinstance(saved_chars, list):
                chars_per_page = [
                    int(value) for value in saved_chars[: len(completed)] if isinstance(value, int)
                ]
            if len(chars_per_page) < len(completed):
                chars_per_page.extend(len(page.text) for page in pages[len(chars_per_page) :])
        for index in range(len(pages), total):
            if context is not None:
                context.check_cancelled()
            parsed, char_count = _extract_page(pdf.pages[index], index)
            pages.append(parsed)
            chars_per_page.append(char_count)
            if context is not None:
                context.state["chars_per_page"] = list(chars_per_page)
                context.page_done(parsed)

    mark_page_furniture(pages)
    document = Document(
        pages=pages,
        source_path=str(path),
        is_digital=is_digital(chars_per_page),
        engine="digital",
        metadata=DocumentMetadata(
            title=_meta_value(metadata, "Title"),
            author=_meta_value(metadata, "Author"),
            subject=_meta_value(metadata, "Subject"),
            keywords=_meta_value(metadata, "Keywords"),
            creator=_meta_value(metadata, "Creator"),
            producer=_meta_value(metadata, "Producer"),
            created=_meta_value(metadata, "CreationDate"),
        ),
    )

    document.metadata.language = detect_language(document.text)
    document.doc_type = detect_doc_type(document.text)

    if not document.is_digital:
        raise UnsupportedDocumentError(
            "El PDF no tiene una capa de texto utilizable en todas sus páginas "
            "(escaneado o mixto). Usa --engine ocr o --engine docling, o deja "
            "que el motor automático lo elija."
        )

    if document.block_count == 0:
        raise UnsupportedDocumentError("No se pudo extraer ningún bloque de texto del PDF.")

    return document


__all__ = [
    "DocType",
    "ProcessingCancelledError",
    "UnsupportedDocumentError",
    "extract",
    "probe",
    "starts_block",
]
