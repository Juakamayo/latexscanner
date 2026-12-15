"""Digital-PDF extraction: text layer -> IR.

Scanned PDFs (no text layer) are rejected here; OCR engines land in M1.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from statistics import mode
from typing import Any

import pdfplumber

from latexscanner.errors import UnsupportedDocumentError
from latexscanner.ingest.classify import detect_doc_type, detect_language, is_digital
from latexscanner.ir.reading_order import sort_blocks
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


@dataclass
class _Char:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    size: float
    fontname: str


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

    @property
    def bbox(self) -> BBox:
        return BBox(x0=self.x0, y0=self.top, x1=self.x1, y1=self.bottom)


def _to_chars(raw: list[dict[str, Any]]) -> list[_Char]:
    chars: list[_Char] = []
    for item in raw:
        text = item.get("text") or ""
        if not text:
            continue
        chars.append(
            _Char(
                text=text,
                x0=float(item["x0"]),
                x1=float(item["x1"]),
                top=float(item["top"]),
                bottom=float(item["bottom"]),
                size=float(item["size"]),
                fontname=str(item.get("fontname") or ""),
            )
        )
    return chars


def _group_lines(chars: list[_Char]) -> list[_Line]:
    """Group characters into visual lines using vertical proximity."""

    if not chars:
        return []

    chars.sort(key=lambda char: (round(char.top, 1), char.x0))
    groups: list[list[_Char]] = []

    for char in chars:
        for group in groups:
            reference = group[0]
            tolerance = max(reference.size, char.size) * 0.45
            if abs(reference.top - char.top) <= tolerance:
                group.append(char)
                break
        else:
            groups.append([char])

    lines: list[_Line] = []
    for group in groups:
        group.sort(key=lambda char: char.x0)
        text = "".join(char.text for char in group)
        if not text.strip():
            continue
        fontname = mode(char.fontname for char in group)
        size = mode(round(char.size, 1) for char in group)
        lowered = fontname.lower()
        lines.append(
            _Line(
                text=text,
                x0=min(char.x0 for char in group),
                x1=max(char.x1 for char in group),
                top=min(char.top for char in group),
                bottom=max(char.bottom for char in group),
                size=float(size),
                fontname=fontname,
                bold="bold" in lowered or "black" in lowered,
                italic="italic" in lowered or "oblique" in lowered,
            )
        )

    lines.sort(key=lambda line: (line.top, line.x0))
    return lines


def _merge_lines(lines: list[_Line]) -> list[_Line]:
    """Merge hard-wrapped lines that belong to the same paragraph."""

    merged: list[_Line] = []
    for line in lines:
        if not merged:
            merged.append(line)
            continue

        previous = merged[-1]
        same_style = abs(previous.size - line.size) < 0.6
        # ``previous.bottom`` tracks the bottom of the *last* absorbed line, so
        # the gap measures leading, not the height of the whole paragraph.
        vertical_gap = line.top - previous.bottom
        continues = vertical_gap <= previous.size * 0.9

        if same_style and continues and not starts_block(line.text):
            joiner = "" if previous.text.endswith("-") and not previous.text.endswith("--") else " "
            merged[-1] = _Line(
                text=previous.text + joiner + line.text.lstrip(),
                x0=min(previous.x0, line.x0),
                x1=max(previous.x1, line.x1),
                top=previous.top,
                bottom=max(previous.bottom, line.bottom),
                size=previous.size,
                fontname=previous.fontname,
                bold=previous.bold,
                italic=previous.italic,
            )
        else:
            merged.append(line)
    return merged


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
) -> tuple[BlockType, int | None]:
    text = line.text.strip()
    at_top = line.top < page_height * 0.05
    at_bottom = line.bottom > page_height * 0.95

    if at_top and len(text) <= 80:
        return BlockType.HEADER, None
    if at_bottom and len(text) <= 80:
        return BlockType.PAGE_NUMBER if text.replace(" ", "").isdigit() else BlockType.FOOTER, None

    size = round(line.size, 1)
    if size >= body * 1.6 and len(text) <= 120:
        return (BlockType.TITLE if page_index == 0 else BlockType.SECTION), 1
    if size >= body * 1.15 and size in levels:
        level = min(levels.index(size) + 1, 3)
        return BlockType.SECTION, level
    if starts_block(text):
        return BlockType.LIST_ITEM, None
    return BlockType.PARAGRAPH, None


def _clean_text(text: str) -> str:
    return " ".join(text.split())


def _extract_page(page: Any, index: int) -> tuple[Page, int]:
    width = float(page.width)
    height = float(page.height)
    raw_chars = page.chars or []
    lines = _group_lines(_to_chars(raw_chars))
    merged = _merge_lines(lines)

    body = _body_size(merged)
    levels = _heading_levels(merged, body, index)

    blocks: list[Block] = []
    for order, line in enumerate(merged):
        block_type, level = _classify_line(
            line,
            body=body,
            levels=levels,
            page_index=index,
            page_height=height,
        )
        text = _clean_text(line.text)
        if not text:
            continue
        blocks.append(
            Block(
                id=f"p{index + 1}-b{order + 1}",
                type=block_type,
                text=text,
                bbox=line.bbox,
                level=level,
                style=TextStyle(
                    font_name=line.fontname,
                    font_size=line.size,
                    bold=line.bold,
                    italic=line.italic,
                    monospace="courier" in line.fontname.lower(),
                ),
                source=BlockSource.DIGITAL,
            )
        )

    ordered = sort_blocks(blocks)
    return Page(index=index, width=width, height=height, blocks=ordered), len(raw_chars)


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


def extract(path: Path) -> Document:
    """Extract a fully digital PDF into the IR."""

    with pdfplumber.open(path) as pdf:
        metadata = pdf.metadata or {}
        pages: list[Page] = []
        chars_per_page: list[int] = []
        for index, page in enumerate(pdf.pages):
            parsed, char_count = _extract_page(page, index)
            pages.append(parsed)
            chars_per_page.append(char_count)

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


__all__ = ["DocType", "UnsupportedDocumentError", "extract", "probe", "starts_block"]
