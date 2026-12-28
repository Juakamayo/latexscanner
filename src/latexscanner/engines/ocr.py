"""Lightweight OCR engine built on RapidOCR (ONNX Runtime, CPU only).

RapidOCR ships its ONNX models inside the wheel, so this engine works fully
offline as soon as the ``ocr`` extra is installed: no downloads, no PyTorch.
It recognises text lines with confidence scores and bboxes; paragraphs,
headings and list items are inferred geometrically.
"""

from __future__ import annotations

import importlib.util
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from latexscanner.engines.base import Engine
from latexscanner.errors import (
    DocumentParseError,
    EngineNotAvailableError,
)
from latexscanner.ingest.classify import detect_doc_type, detect_language
from latexscanner.ingest.furniture import mark_page_furniture
from latexscanner.ingest.pdf import starts_block
from latexscanner.ir.reading_order import layout_order
from latexscanner.ir.schema import (
    BBox,
    Block,
    BlockSource,
    BlockType,
    Document,
    Page,
    TextStyle,
)
from latexscanner.preprocess.render import (
    image_dpi,
    load_image,
    pdf_page_count,
    render_pdf_page,
)
from latexscanner.progress import RunContext

_RAPIDOCR_PARAMS = {"Global.log_level": "error", "Global.max_side_len": 2600}

_ENGINE: Any = None


def _get_engine() -> Any:
    global _ENGINE
    if _ENGINE is None:
        from rapidocr import RapidOCR

        _ENGINE = RapidOCR(params=dict(_RAPIDOCR_PARAMS))
    return _ENGINE


#: Mean advance of running text, in em. Capitals are about a quarter wider.
_MEAN_ADVANCE = 0.5
_CAPITALS_FACTOR = 1.25
#: Below this length the mean advance is too noisy to compare sizes.
_MIN_SIZED_CHARS = 4
_HEADING_RATIO = 1.2


def _estimate_size(text: str, width: float) -> float:
    """Font size from the mean character width.

    Detector boxes are padded and depend on ascenders and descenders, so their
    height barely separates a heading from body text. Width per character does,
    and it also grows with bold type.
    """

    size = width / max(len(text), 1) / _MEAN_ADVANCE
    return size / _CAPITALS_FACTOR if text.isupper() else size


@dataclass
class _Line:
    text: str
    score: float
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def height(self) -> float:
        return max(self.y1 - self.y0, 1.0)

    @property
    def width(self) -> float:
        return max(self.x1 - self.x0, 1.0)

    @property
    def size(self) -> float:
        return _estimate_size(self.text, self.width)


@dataclass
class _Group:
    lines: list[_Line]
    text: str
    score: float
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def height(self) -> float:
        """Median line height: robust against ascenders/descenders."""

        heights = sorted(line.height for line in self.lines)
        return heights[len(heights) // 2]

    @property
    def size(self) -> float:
        """Estimated font size: that of the longest line, the least noisy one."""

        return max(self.lines, key=lambda line: len(line.text)).size

    @property
    def width(self) -> float:
        return max(self.x1 - self.x0, 1.0)


def lines_from_result(result: Any, scale: float) -> list[_Line]:
    """Convert a RapidOCR result into point-space lines sorted top-down."""

    texts = getattr(result, "txts", None)
    boxes = getattr(result, "boxes", None)
    scores = getattr(result, "scores", None)
    if texts is None or boxes is None or scores is None:
        return []

    lines: list[_Line] = []
    for text, box, score in zip(texts, boxes, scores, strict=False):
        cleaned = " ".join(str(text).split())
        if not cleaned:
            continue
        xs = [float(point[0]) for point in box]
        ys = [float(point[1]) for point in box]
        lines.append(
            _Line(
                text=cleaned,
                score=float(score),
                x0=min(xs) * scale,
                y0=min(ys) * scale,
                x1=max(xs) * scale,
                y1=max(ys) * scale,
            )
        )
    lines.sort(key=lambda line: (line.y0, line.x0))
    return lines


def _can_merge(group: _Group, line: _Line) -> bool:
    """Whether ``line`` continues the paragraph represented by ``group``."""

    if starts_block(line.text):
        return False
    if (
        min(len(line.text), len(group.text)) >= _MIN_SIZED_CHARS
        and max(line.size, group.size) > min(line.size, group.size) * 1.3
    ):
        return False
    gap = line.y0 - group.y1
    if gap < -0.5 * group.height or gap > 0.75 * group.height:
        return False
    overlap = min(group.x1, line.x1) - max(group.x0, line.x0)
    return overlap >= 0.6 * min(group.width, line.width)


def _join(previous: str, following: str) -> str:
    if previous.endswith("-") and not previous.endswith("--") and following[:1].islower():
        return previous[:-1] + following
    return previous + " " + following


def group_lines(lines: list[_Line]) -> list[_Group]:
    """Merge consecutive OCR lines into paragraphs."""

    groups: list[_Group] = []
    for line in lines:
        if groups and _can_merge(groups[-1], line):
            group = groups[-1]
            group.lines.append(line)
            group.text = _join(group.text, line.text)
            total = sum(len(item.text) for item in group.lines)
            group.score = sum(item.score * len(item.text) for item in group.lines) / max(total, 1)
            group.x0 = min(group.x0, line.x0)
            group.y0 = min(group.y0, line.y0)
            group.x1 = max(group.x1, line.x1)
            group.y1 = max(group.y1, line.y1)
        else:
            groups.append(
                _Group(
                    lines=[line],
                    text=line.text,
                    score=line.score,
                    x0=line.x0,
                    y0=line.y0,
                    x1=line.x1,
                    y1=line.y1,
                )
            )
    return groups


def _body_size(groups: list[_Group]) -> float:
    """Character-weighted median font size of the page (the 'body text' size)."""

    weighted = sorted((group.size, len(group.text)) for group in groups)
    half = sum(weight for _, weight in weighted) / 2
    seen = 0
    for size, weight in weighted:
        seen += weight
        if seen >= half:
            return size
    return 12.0


def _is_heading_like(group: _Group, body: float) -> bool:
    return (
        _MIN_SIZED_CHARS <= len(group.text) <= 120
        and group.size >= body * _HEADING_RATIO
        and not starts_block(group.text)
    )


def _heading_sizes(groups: list[_Group], body: float, title_index: int | None) -> list[float]:
    sizes: list[float] = []
    for index, group in sorted(enumerate(groups), key=lambda pair: pair[1].size, reverse=True):
        if index == title_index or not _is_heading_like(group, body):
            continue
        if all(abs(group.size - size) / size > 0.10 for size in sizes):
            sizes.append(group.size)
    return sizes


def _find_title(groups: list[_Group], body: float, page_index: int) -> int | None:
    """First short, clearly larger line on the cover page is the document title."""

    if page_index != 0:
        return None
    return next((i for i, group in enumerate(groups) if _is_heading_like(group, body)), None)


def _build_blocks(groups: list[_Group], page_index: int, page_height: float) -> list[Block]:
    body = _body_size(groups)
    title_index = _find_title(groups, body, page_index)
    heading_sizes = _heading_sizes(groups, body, title_index)
    blocks: list[Block] = []

    for order, group in enumerate(groups):
        text = group.text.strip()
        if not text:
            continue
        size = group.size
        block_type = BlockType.PARAGRAPH
        level: int | None = None

        if group.y1 < page_height * 0.05 and len(text) <= 80:
            block_type = BlockType.HEADER
        elif group.y0 > page_height * 0.93 and len(text) <= 80:
            block_type = (
                BlockType.PAGE_NUMBER if text.replace(" ", "").isdigit() else BlockType.FOOTER
            )
        elif order == title_index:
            block_type = BlockType.TITLE
            level = 1
        elif _is_heading_like(group, body):
            for index, heading_size in enumerate(heading_sizes):
                if abs(size - heading_size) / heading_size <= 0.10:
                    block_type = BlockType.SECTION
                    level = min(index + 1, 3)
                    break

        if block_type is BlockType.PARAGRAPH and starts_block(text):
            block_type = BlockType.LIST_ITEM

        blocks.append(
            Block(
                id=f"p{page_index + 1}-b{order + 1}",
                type=block_type,
                text=text,
                bbox=BBox(x0=group.x0, y0=group.y0, x1=group.x1, y1=group.y1),
                style=TextStyle(font_size=round(size, 1)),
                level=level,
                confidence=max(0.0, min(1.0, group.score)),
                reading_order=order,
                source=BlockSource.OCR,
            )
        )
    return blocks


class OcrEngine(Engine):
    name = "ocr"
    tier = "cpu"

    def available(self) -> bool:
        return importlib.util.find_spec("rapidocr") is not None

    def parse(
        self,
        path: Path,
        *,
        dpi: int = 200,
        assets_dir: Path | None = None,
        context: RunContext | None = None,
    ) -> Document:
        del assets_dir
        if not self.available():
            raise EngineNotAvailableError(
                "El motor OCR no está instalado. Instálalo con: uv sync --extra ocr"
            )

        engine = _get_engine()
        import numpy as np

        is_pdf = path.suffix.lower() == ".pdf"
        page_dpi = float(dpi) if is_pdf else image_dpi(path)
        scale = 72.0 / page_dpi
        single_image = None if is_pdf else load_image(path)
        total = pdf_page_count(path) if is_pdf else 1
        completed = list(context.completed_pages) if context is not None else []
        if context is not None:
            context.total_pages = total
            if len(completed) > total:
                completed = []
            context.report(
                "extract",
                len(completed),
                total,
                f"Reconociendo con OCR: página {min(len(completed) + 1, total)} de {total}",
            )
        pages: list[Page] = list(completed)

        for index in range(len(pages), total):
            if context is not None:
                context.check_cancelled()
            image = render_pdf_page(path, index, dpi=dpi) if is_pdf else single_image
            assert image is not None
            result = engine(np.asarray(image))
            lines = layout_order(
                lines_from_result(result, scale),
                lambda line: BBox(x0=line.x0, y0=line.y0, x1=line.x1, y1=line.y1),
            )
            groups = group_lines(lines)
            width = image.width * scale
            height = image.height * scale
            page = Page(
                index=index,
                width=width,
                height=height,
                blocks=_build_blocks(groups, index, height),
            )
            pages.append(page)
            if context is not None:
                context.page_done(page)

        mark_page_furniture(pages)
        document = Document(pages=pages, source_path=str(path), is_digital=False, engine=self.name)
        text = document.text
        document.metadata.language = detect_language(text)
        document.doc_type = detect_doc_type(text)
        document.metadata.title = next(
            (
                block.text
                for page in pages
                for block in page.blocks
                if block.type is BlockType.TITLE
            ),
            None,
        )

        if document.block_count == 0:
            raise DocumentParseError("El OCR no detectó texto en el documento.")
        return document


__all__ = ["OcrEngine", "group_lines", "lines_from_result"]
