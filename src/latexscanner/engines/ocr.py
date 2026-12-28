"""Lightweight OCR engine built on RapidOCR (ONNX Runtime, CPU only).

RapidOCR ships its ONNX models inside the wheel, so this engine works fully
offline as soon as the ``ocr`` extra is installed: no downloads, no PyTorch.
It recognises text lines with confidence scores and bboxes; paragraphs,
headings and list items are inferred geometrically.
"""

from __future__ import annotations

import importlib.util
from dataclasses import dataclass, field
from itertools import pairwise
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
class Word:
    """A word as it was read, with its place in the units of its line."""

    text: str
    score: float
    box: tuple[float, float, float, float]


@dataclass
class _Line:
    text: str
    score: float
    x0: float
    y0: float
    x1: float
    y1: float
    bold: bool = False
    #: Font size measured on the image; 0 when only the text box is known.
    measured: float = 0.0
    #: Free space up to the right edge of its column.
    room: float = 0.0
    words: list[Word] = field(default_factory=list)

    @property
    def height(self) -> float:
        return max(self.y1 - self.y0, 1.0)

    @property
    def width(self) -> float:
        return max(self.x1 - self.x0, 1.0)

    @property
    def size(self) -> float:
        return self.measured or _estimate_size(self.text, self.width)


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


def _words_of(text: str, pieces: Any, scale: float) -> list[Word]:
    """Score of each word of ``text``: that of its worst piece."""

    remaining = list(pieces or [])
    words: list[Word] = []
    for token in text.split():
        length = 0
        used: list[Any] = []
        while remaining and length < len(token):
            used.append(remaining.pop(0))
            length += len("".join(str(used[-1][0]).split()))
        points = [point for piece in used for point in piece[2]]
        if length != len(token) or not points:
            return []
        xs, ys = [float(p[0]) * scale for p in points], [float(p[1]) * scale for p in points]
        score = min(float(piece[1]) for piece in used)
        words.append(Word(token, score, (min(xs), min(ys), max(xs), max(ys))))
    return words


def lines_from_result(result: Any, scale: float) -> list[_Line]:
    """Convert a RapidOCR result into point-space lines sorted top-down."""

    texts = getattr(result, "txts", None)
    boxes = getattr(result, "boxes", None)
    scores = getattr(result, "scores", None)
    if texts is None or boxes is None or scores is None:
        return []

    pieces = getattr(result, "word_results", None) or [()] * len(texts)
    lines: list[_Line] = []
    for text, box, score, parts in zip(texts, boxes, scores, pieces, strict=False):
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
                words=_words_of(cleaned, parts, scale),
            )
        )
    lines.sort(key=lambda line: (line.y0, line.x0))
    return lines


def _breaks_after(line: _Line, following: _Line) -> bool:
    """Whether the next word would have fitted: the line was ended on purpose."""

    word = following.text.split()[0]
    needed = following.width * (len(word) + 1) / len(following.text)
    return line.room > needed + 0.5 * line.size


def _mark_room(lines: list[_Line]) -> None:
    for line in lines:
        column = [other.x1 for other in lines if abs(other.x0 - line.x0) < line.size]
        # One line alone does not tell where its column ends.
        line.room = max(column) - line.x1 if len(column) > 2 else 0.0


def _can_merge(group: _Group, line: _Line) -> bool:
    """Whether ``line`` continues the paragraph represented by ``group``."""

    if starts_block(line.text) or line.bold != group.lines[-1].bold:
        return False
    if (
        min(len(line.text), len(group.text)) >= _MIN_SIZED_CHARS
        and max(line.size, group.size) > min(line.size, group.size) * 1.3
    ):
        return False
    gap = line.y0 - group.y1
    if gap < -0.5 * group.height or gap > 0.75 * group.height:
        return False
    wrapped = any(not _breaks_after(a, b) for a, b in pairwise(group.lines))
    if wrapped and _breaks_after(group.lines[-1], line):
        return False  # Last line of a paragraph.
    overlap = min(group.x1, line.x1) - max(group.x0, line.x0)
    return overlap >= 0.6 * min(group.width, line.width)


def _join(previous: str, following: str) -> str:
    if previous.endswith("-") and not previous.endswith("--") and following[:1].islower():
        return previous[:-1] + following
    return previous + " " + following


def _group_words(group: _Group) -> list[list[Any]]:
    """Words of the paragraph; those split by a hyphen are joined, as in its text."""

    words: list[list[Any]] = []
    end = ""
    for line in group.lines:
        current = [[word.text, round(word.score, 3), *word.box] for word in line.words]
        if words and current and _join(end, line.text) != f"{end} {line.text}":
            first = current.pop(0)
            words[-1][0] = words[-1][0][:-1] + first[0]
            words[-1][1] = min(words[-1][1], first[1])
        words += current
        end = line.text
    return words


def group_lines(lines: list[_Line]) -> list[_Group]:
    """Merge consecutive OCR lines into paragraphs."""

    groups: list[_Group] = []
    for line in lines:
        if groups and _can_merge(groups[-1], line):
            group = groups[-1]
            # Addresses and similar: short lines that must stay apart.
            broken = _breaks_after(group.lines[-1], line)
            group.lines.append(line)
            group.text = f"{group.text}\n{line.text}" if broken else _join(group.text, line.text)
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
    # Bold text is wider: alone in one short line it is a heading at any size.
    bold = all(line.bold for line in group.lines)
    alone = bold and len(group.lines) == 1 and len(group.text) <= 80 and group.text[-1] not in ".,;"
    return (
        _MIN_SIZED_CHARS <= len(group.text) <= 120
        and (alone or group.size >= body * _HEADING_RATIO)
        and not starts_block(group.text)
    )


def _heading_sizes(groups: list[_Group], body: float, title_index: int | None) -> list[float]:
    sizes: list[float] = []
    # Up to 25 % apart is the noise of a scan, not another level.
    for index, group in sorted(enumerate(groups), key=lambda pair: pair[1].size, reverse=True):
        if index == title_index or not _is_heading_like(group, body):
            continue
        if all(abs(group.size - size) / size > 0.25 for size in sizes):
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
                if abs(size - heading_size) / heading_size <= 0.25:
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
                style=TextStyle(
                    font_size=round(size, 1), bold=all(line.bold for line in group.lines)
                ),
                level=level,
                confidence=max(0.0, min(1.0, group.score)),
                reading_order=order,
                source=BlockSource.OCR,
                data={"words": words} if (words := _group_words(group)) else {},
            )
        )
    return blocks


def _page_blocks(
    engine: Any,
    image: Any,
    unit: float,
    index: int,
    assets_dir: Path | None,
    pdf: Path | None,
) -> list[Block]:
    """Blocks of a page in reading order. ``unit`` is the number of pixels per point."""

    import numpy as np

    from latexscanner.engines import page_layout as pl
    from latexscanner.engines.scan_blocks import PageBuilder, TextLine, place

    scan = pl.analyze(image, unit)
    lines = [
        TextLine(line.text, line.score, (line.x0, line.y0, line.x1, line.y1), words=line.words)
        for line in lines_from_result(engine(scan.image, return_word_box=True), 1.0)
    ]
    sharp_page: list[tuple[Any, float]] = []

    def sharp() -> tuple[Any, float]:
        """Page used for the images: rendered at 300 dpi when the source allows it."""

        if not sharp_page:
            factor = 300 / (unit * 72)
            if pdf is None or factor <= 1.05:
                sharp_page.append((scan.image, 1.0))
            else:
                page = np.asarray(render_pdf_page(pdf, index, dpi=300))
                sharp_page.append(
                    (pl.rotate_page(page, scan.angle), page.shape[1] / scan.image.shape[1])
                )
        return sharp_page[0]

    def read(box: pl.Box) -> tuple[str, float]:
        x0, y0, x1, y1 = box
        crop = scan.image[y0:y1, x0:x1]
        result = engine(crop, use_det=False, use_cls=False, use_rec=True)
        texts, scores = getattr(result, "txts", None), getattr(result, "scores", None)
        return (" ".join(str(texts[0]).split()), float(scores[0])) if texts and scores else ("", 0)

    builder = PageBuilder(
        scan, lines, page_index=index, assets_dir=assets_dir, sharp=sharp, read=read
    )
    builder.add_tables()
    builder.add_drawings()

    text = [
        _Line(
            line.text,
            line.score,
            line.box[0] / unit,
            line.box[1] / unit,
            line.box[2] / unit,
            line.box[3] / unit,
            line.bold,
            line.size,
            words=[Word(w.text, w.score, place(scan, w.box)) for w in line.known_words],
        )
        for line in builder.lines
    ]
    text.sort(key=lambda line: (line.y0, line.x0))
    _mark_room(text)
    items: list[_Line | Block] = [*text, *builder.blocks]
    ordered = layout_order(
        items,
        lambda item: (
            item.bbox or BBox(x0=0, y0=0, x1=0, y1=0)
            if isinstance(item, Block)
            else BBox(x0=item.x0, y0=item.y0, x1=item.x1, y1=item.y1)
        ),
    )
    runs: list[list[_Line] | Block] = []
    for item in ordered:
        if isinstance(item, Block):
            runs.append(item)
        elif runs and isinstance(runs[-1], list):
            runs[-1].append(item)
        else:
            runs.append([item])
    grouped = [run if isinstance(run, Block) else group_lines(run) for run in runs]
    groups = [group for run in grouped if isinstance(run, list) for group in run]
    height = scan.image.shape[0] / unit
    text_blocks = iter(_build_blocks(groups, index, height))
    blocks: list[Block] = []
    for run in grouped:
        blocks.extend([run] if isinstance(run, Block) else [next(text_blocks) for _ in run])
    _mark_alignment(blocks, scan.image.shape[1] / unit)
    _mark_rules(blocks, [tuple(value / unit for value in rule) for rule in scan.rules])
    for order, block in enumerate(blocks):
        block.id = f"p{index + 1}-b{order + 1}"
        block.reading_order = order
    return blocks


def _mark_alignment(blocks: list[Block], page_width: float) -> None:
    boxes = [block.bbox for block in blocks if block.bbox is not None]
    if not boxes:
        return
    left, right = min(box.x0 for box in boxes), max(box.x1 for box in boxes)
    if right - left < 0.5 * page_width:
        left, right = 0.12 * page_width, 0.88 * page_width
    span = right - left
    for block in blocks:
        box = block.bbox
        if box is None or block.type in {BlockType.TABLE, BlockType.LIST_ITEM}:
            continue
        before, after = box.x0 - left, right - box.x1
        if min(before, after) > 0.05 * span and abs(before - after) < 0.05 * span:
            block.style.alignment = "center"
        elif before > 0.4 * span and after < 0.02 * span:
            block.style.alignment = "right"


def _mark_rules(blocks: list[Block], rules: list[tuple[float, ...]]) -> None:
    """Remember the full-width lines that separate parts of the page."""

    boxes = [block.bbox for block in blocks if block.bbox is not None]
    if not boxes:
        return
    span = max(box.x1 for box in boxes) - min(box.x0 for box in boxes)
    for x0, _, x1, y1 in rules:
        above = [
            block
            for block in blocks
            if block.bbox is not None and block.bbox.y1 <= y1 + 3 and block.type in _RULED_TYPES
        ]
        if x1 - x0 >= 0.7 * span and above:
            nearest = max(above, key=lambda b: b.bbox.y1 if b.bbox else 0)
            nearest.data["rule_below"] = True


_RULED_TYPES = {BlockType.TITLE, BlockType.SECTION, BlockType.PARAGRAPH, BlockType.HEADER}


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
            page = Page(
                index=index,
                width=image.width * scale,
                height=image.height * scale,
                blocks=_page_blocks(
                    engine,
                    np.asarray(image),
                    1 / scale,
                    index,
                    assets_dir,
                    path if is_pdf else None,
                ),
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
