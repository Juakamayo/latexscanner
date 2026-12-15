"""Reading-order helpers.

M0 uses a simple top-to-bottom, left-to-right ordering. Multi-column detection
arrives with the layout engine in M1.
"""

from __future__ import annotations

from collections.abc import Iterable

from latexscanner.ir.schema import Block


def sort_blocks(blocks: Iterable[Block]) -> list[Block]:
    """Return blocks in visual reading order and renumber them."""

    ordered = sorted(
        blocks,
        key=lambda block: (
            block.bbox.y0 if block.bbox else 0.0,
            block.bbox.x0 if block.bbox else 0.0,
        ),
    )
    for index, block in enumerate(ordered):
        block.reading_order = index
    return ordered
