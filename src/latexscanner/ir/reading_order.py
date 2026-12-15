"""Layout-aware reading order.

Implements a small XY-cut variant:

- First look for a vertical whitespace gutter spanning the current region
  (multi-column layouts). If found, order the left columns before the right
  ones, recursively.
- Otherwise split at the largest horizontal whitespace band and recurse. This
  isolates full-width elements (titles, wide tables/figures) above and below
  two-column regions without interleaving their columns.

Only bounding boxes are used, so the same helper works for digital lines,
OCR lines and IR blocks.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from itertools import pairwise

from latexscanner.ir.schema import BBox, Block

#: Minimum width (page points) of a whitespace band to be considered a column gutter.
MIN_GUTTER = 14.0

type ItemBox[T] = tuple[T, BBox]


def _find_vertical_gutter(boxes: Sequence[BBox]) -> float | None:
    """Return the x midpoint of the widest interior gap, or ``None``."""

    if len(boxes) < 2:
        return None
    intervals = sorted((box.x0, box.x1) for box in boxes)
    merged: list[list[float]] = []
    for x0, x1 in intervals:
        if not merged or x0 > merged[-1][1]:
            merged.append([x0, x1])
        else:
            merged[-1][1] = max(merged[-1][1], x1)
    best: float | None = None
    best_gap = 0.0
    for left, right in pairwise(merged):
        gap = right[0] - left[1]
        if gap >= MIN_GUTTER and gap > best_gap:
            best_gap = gap
            best = (left[1] + right[0]) / 2.0
    return best


def _split_horizontally[T](
    paired: Sequence[ItemBox[T]],
) -> tuple[list[ItemBox[T]], list[ItemBox[T]]]:
    """Split items at the largest horizontal whitespace band."""

    ordered = sorted(paired, key=lambda pair: pair[1].y0)
    max_bottom = ordered[0][1].y1
    best_gap = 0.0
    split_at = 0
    for index in range(1, len(ordered)):
        box = ordered[index][1]
        if box.y0 > max_bottom:
            gap = box.y0 - max_bottom
            if gap > best_gap:
                best_gap = gap
                split_at = index
        max_bottom = max(max_bottom, box.y1)
    if split_at == 0:
        return [], []
    return ordered[:split_at], ordered[split_at:]


def _order[T](paired: Sequence[ItemBox[T]]) -> list[T]:
    if len(paired) <= 1:
        return [item for item, _ in paired]

    boxes = [box for _, box in paired]
    gutter = _find_vertical_gutter(boxes)
    if gutter is not None:
        left = [pair for pair in paired if pair[1].x1 <= gutter]
        right = [pair for pair in paired if pair[1].x0 >= gutter]
        if left and right:
            return _order(left) + _order(right)

    top, bottom = _split_horizontally(paired)
    if top and bottom:
        return _order(top) + _order(bottom)

    # Fully overlapping region with no gutter: stable top-to-bottom, left-to-right.
    fallback = sorted(paired, key=lambda pair: (pair[1].y0, pair[1].x0))
    return [item for item, _ in fallback]


def layout_order[T](items: Iterable[T], bbox_of: Callable[[T], BBox | None]) -> list[T]:
    """Return ``items`` in layout-aware reading order."""

    paired: list[ItemBox[T]] = []
    unboxed: list[T] = []
    for item in items:
        bbox = bbox_of(item)
        if bbox is None:
            unboxed.append(item)
        else:
            paired.append((item, bbox))
    return _order(paired) + unboxed


def sort_blocks(blocks: Iterable[Block]) -> list[Block]:
    """Return blocks in layout-aware reading order and renumber them."""

    ordered = layout_order(list(blocks), lambda block: block.bbox)
    for index, block in enumerate(ordered):
        block.reading_order = index
    return ordered


__all__ = ["MIN_GUTTER", "layout_order", "sort_blocks"]
