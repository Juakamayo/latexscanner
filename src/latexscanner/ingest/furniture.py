"""Page numbers and running heads, which do not belong to the text."""

from __future__ import annotations

import re
from collections import defaultdict

from latexscanner.ir.schema import Block, BlockType, Page

_PAGE_NUMBER = re.compile(
    r"^(?:(?:page|p[áa]gina|p[áa]g\.?)\s*)?[-\u2013\u2014]?\s*(?:\d{1,4}|[ivxl]{1,7})\s*"
    r"[-\u2013\u2014]?(?:\s*(?:/|of|de)\s*\d{1,4})?$",
    re.IGNORECASE,
)
_TEXT_TYPES = {BlockType.PARAGRAPH, BlockType.SECTION, BlockType.LIST_ITEM, BlockType.FORMULA}
#: Pages that must share a line, at the same height, to consider it a running head.
_MIN_REPEATS = 3


def _edge_blocks(page: Page) -> list[tuple[Block, BlockType]]:
    """First and last text of a page, when clearly apart from the rest."""

    placed = [(block, block.bbox) for block in page.blocks if block.bbox is not None]
    found: list[tuple[Block, BlockType]] = []
    for block, box in placed:
        if block.type not in _TEXT_TYPES or len(block.text) > 100:
            continue
        gap = 1.2 * (box.y1 - box.y0)
        others = [other for item, other in placed if item is not block]
        if box.y0 > page.height * 0.85 and all(o.y1 < box.y0 - gap for o in others):
            found.append((block, BlockType.FOOTER))
        elif box.y1 < page.height * 0.15 and all(o.y0 > box.y1 + gap for o in others):
            found.append((block, BlockType.HEADER))
    return found


def mark_page_furniture(pages: list[Page]) -> None:
    repeated: dict[tuple[BlockType, str], list[tuple[Block, float]]] = defaultdict(list)
    for page in pages:
        for block, edge in _edge_blocks(page):
            if _PAGE_NUMBER.match(block.text.strip()):
                block.type, block.level = BlockType.PAGE_NUMBER, None
            elif block.bbox is not None:
                key = re.sub(r"\d+", "#", block.text)
                repeated[edge, key].append((block, block.bbox.y0))
    for (edge, _), items in repeated.items():
        heights = [y for _, y in items]
        if len(items) >= _MIN_REPEATS and max(heights) - min(heights) <= 5:
            for block, _ in items:
                block.type, block.level = edge, None


__all__ = ["mark_page_furniture"]
