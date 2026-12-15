from __future__ import annotations

from latexscanner.ir.reading_order import layout_order, sort_blocks
from latexscanner.ir.schema import BBox, Block, BlockType


def _box(x0: float, y0: float, x1: float, y1: float) -> BBox:
    return BBox(x0=x0, y0=y0, x1=x1, y1=y1)


def _block(block_id: str, bbox: BBox) -> Block:
    return Block(id=block_id, type=BlockType.PARAGRAPH, text=block_id, bbox=bbox)


def test_layout_orders_columns_left_then_right_under_spanning_title() -> None:
    title = _block("title", _box(100, 40, 500, 70))
    left1 = _block("left1", _box(60, 100, 280, 114))
    left2 = _block("left2", _box(60, 120, 280, 134))
    right1 = _block("right1", _box(340, 100, 540, 114))
    right2 = _block("right2", _box(340, 120, 540, 134))

    ordered = layout_order([right2, left2, right1, title, left1], lambda block: block.bbox)
    assert [block.id for block in ordered] == ["title", "left1", "left2", "right1", "right2"]


def test_layout_single_column_top_to_bottom() -> None:
    first = _block("first", _box(72, 100, 500, 114))
    second = _block("second", _box(72, 120, 500, 134))
    third = _block("third", _box(72, 140, 500, 154))
    ordered = layout_order([third, first, second], lambda block: block.bbox)
    assert [block.id for block in ordered] == ["first", "second", "third"]


def test_layout_orders_items_without_bbox_last() -> None:
    with_box = _block("with", _box(72, 100, 500, 114))
    without_box = Block(id="without", type=BlockType.PARAGRAPH, text="no bbox")
    ordered = layout_order([without_box, with_box], lambda block: block.bbox)
    assert [block.id for block in ordered] == ["with", "without"]


def test_sort_blocks_renumbers_reading_order() -> None:
    blocks = [
        _block("right", _box(340, 100, 540, 114)),
        _block("left", _box(60, 100, 280, 114)),
    ]
    ordered = sort_blocks(blocks)
    assert [block.id for block in ordered] == ["left", "right"]
    assert [block.reading_order for block in ordered] == [0, 1]
