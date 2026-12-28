"""Turn the visual structure of a scanned page into IR blocks."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from latexscanner.engines import page_layout as pl
from latexscanner.engines.ocr import Word
from latexscanner.ir.schema import BBox, Block, BlockSource, BlockType

#: ``box -> (text, score)`` for a single line of text.
Reader = Callable[[pl.Box], tuple[str, float]]


#: Height of a capital letter in a font of size 1.
_CAPITAL_HEIGHT = 0.72


@dataclass
class TextLine:
    """OCR line in pixels of the deskewed page."""

    text: str
    score: float
    box: tuple[float, float, float, float]
    bold: bool = False
    #: Font size in points, from the height of its letters.
    size: float = 0.0
    words: list[Word] = field(default_factory=list)
    handwritten: bool = False

    @property
    def known_words(self) -> list[Word]:
        """Its words; with the score of the line when they were not read one by one."""

        return self.words or [Word(text, self.score, self.box) for text in self.text.split()]

    @property
    def middle(self) -> float:
        return (self.box[1] + self.box[3]) / 2


def _agree_on_bold(cells: list[dict[str, Any]]) -> None:
    """One or two characters are too few to tell bold: follow the column."""

    for column in {cell["col"] for cell in cells}:
        body = [c for c in cells if c["col"] == column and c["row"] and c["text"]]
        bold = sum(bool(cell.get("bold")) for cell in body) > len(body) / 2
        for cell in body:
            if len(body) > 2 and len(cell["text"]) <= 2:
                cell["bold"] = bold


def place(
    scan: pl.Scan, box: tuple[float, float, float, float]
) -> tuple[float, float, float, float]:
    """Fractions of the original page, before it was straightened, that ``box`` covers."""

    height, width = scan.image.shape[:2]
    angle = math.radians(scan.angle)
    x, y = (box[0] + box[2]) / 2 - width / 2, (box[1] + box[3]) / 2 - height / 2
    x, y = (
        x * math.cos(angle) - y * math.sin(angle) + width / 2,
        x * math.sin(angle) + y * math.cos(angle) + height / 2,
    )
    half_width, half_height = (box[2] - box[0]) / 2, (box[3] - box[1]) / 2
    return (
        round((x - half_width) / width, 4),
        round((y - half_height) / height, 4),
        round((x + half_width) / width, 4),
        round((y + half_height) / height, 4),
    )


def _words(scan: pl.Scan, lines: list[TextLine]) -> list[list[Any]]:
    return [
        [word.text, round(word.score, 3), *place(scan, word.box)]
        for line in lines
        for word in line.known_words
    ]


class PageBuilder:
    def __init__(
        self,
        scan: pl.Scan,
        lines: list[TextLine],
        *,
        page_index: int,
        assets_dir: Path | None,
        sharp: Callable[[], tuple[Any, float]],
        read: Reader,
    ) -> None:
        self.scan = scan
        self.lines = lines
        self.page_index = page_index
        self.assets_dir = assets_dir
        self.sharp = sharp
        self.read = read
        self.blocks: list[Block] = []
        self.images = 0
        self._inspect_lines()

    def _inspect_lines(self) -> None:
        shapes = [pl.measure(self.scan, line.box, line.text) for line in self.lines]
        weights: list[float] = []
        for line, shape in zip(self.lines, shapes, strict=True):
            line.size = shape.tall / _CAPITAL_HEIGHT
            in_cell = any(pl.inside(pl.center_of(line.box), g.box) for g in self.scan.grids)
            line.handwritten = pl.is_handwritten(line.text, line.score, shape, in_cell)
            if not line.handwritten and shape.tall:
                weight = shape.stroke / shape.tall
                weights.extend([weight] * sum(char.islower() for char in line.text))
        if not weights:
            return
        regular = sorted(weights)[len(weights) // 2]
        for line, shape in zip(self.lines, shapes, strict=True):
            line.bold = (
                not line.handwritten
                and shape.tall > 0
                and shape.stroke / shape.tall > 1.22 * regular
            )

    def _bbox(self, box: tuple[float, float, float, float]) -> BBox:
        unit = self.scan.unit
        return BBox(x0=box[0] / unit, y0=box[1] / unit, x1=box[2] / unit, y1=box[3] / unit)

    def _image(self, ids: list[int], kind: str) -> dict[str, Any]:
        """Save some ink as an image and describe it, with its printed width."""

        self.images += 1
        ids = pl.without_specks(self.scan, ids)
        box = pl.bounds(self.scan, ids)
        entry: dict[str, Any] = {
            "width": round((box[2] - box[0]) / self.scan.unit + 4, 1),
            "height": round((box[3] - box[1]) / self.scan.unit + 4, 1),
            "place": place(self.scan, box),
        }
        if self.assets_dir is not None:
            from PIL import Image

            name = f"{kind}-p{self.page_index + 1}-{self.images}.png"
            self.assets_dir.mkdir(parents=True, exist_ok=True)
            picture = Image.fromarray(pl.cut_out(self.scan, ids, self.sharp))
            picture.save(self.assets_dir / name, optimize=True)
            entry["image"] = name
        return entry

    # Tables -----------------------------------------------------------------

    def _split_between_cells(self, grid: pl.Grid) -> None:
        """Read again, cell by cell, the lines that OCR joined across a border."""

        kept: list[TextLine] = []
        for line in self.lines:
            touched = [
                cell
                for cell in grid.cells
                if cell.box[1] <= line.middle <= cell.box[3]
                and min(cell.box[2], line.box[2]) - max(cell.box[0], line.box[0])
                > 6 * self.scan.unit
            ]
            if len(touched) < 2 or not pl.inside(pl.center_of(line.box), grid.box):
                kept.append(line)
                continue
            for cell in touched:
                inner = (
                    int(max(cell.box[0] + 2, line.box[0])),
                    int(line.box[1]),
                    int(min(cell.box[2] - 2, line.box[2])),
                    int(line.box[3]),
                )
                if not pl.components_in(self.scan, inner):
                    continue
                text, score = self.read(inner)
                if text:
                    kept.append(TextLine(text, score, inner))
        if len(kept) != len(self.lines):
            self.lines = kept
            self._inspect_lines()

    def _ink_by_cell(self, grid: pl.Grid) -> dict[int, list[int]]:
        """Assign ink to cells; tails of letters go back to the cell above."""

        unit = self.scan.unit
        owner: dict[int, list[int]] = {}
        for index, cell in enumerate(grid.cells):
            for i in pl.components_in(self.scan, cell.box):
                x, y, w, h, area = (int(v) for v in self.scan.stats[i])
                if area < (0.7 * unit) ** 2 or (min(w, h) < 1.2 * unit and max(w, h) > 8 * unit):
                    continue  # Specks and remains of the lines.
                target = index
                if y <= cell.box[1] + 2 * unit and h < 0.5 * (cell.box[3] - cell.box[1]):
                    for other, above in enumerate(grid.cells):
                        if (
                            abs(above.box[3] - cell.box[1]) <= 1
                            and above.box[0] <= x + w / 2 <= above.box[2]
                            and self._touches_bottom(above, x, x + w)
                        ):
                            target = other
                owner.setdefault(target, []).append(i)
        return owner

    def _touches_bottom(self, cell: pl.Cell, x0: int, x1: int) -> bool:
        unit = self.scan.unit
        near = (x0 - 3 * unit, cell.box[1], x1 + 3 * unit, cell.box[3])
        for i in pl.components_in(self.scan, cell.box):
            x, y, w, h, _ = (int(v) for v in self.scan.stats[i])
            if y + h >= cell.box[3] - 2.5 * unit and x <= near[2] and x + w >= near[0]:
                return True
        return False

    def _cell_content(self, cell: pl.Cell, ink: list[int]) -> dict[str, Any]:
        unit = self.scan.unit
        lines = [line for line in self.lines if pl.inside(pl.center_of(line.box), cell.box)]
        printed = [line for line in lines if not line.handwritten]
        written = [line for line in lines if line.handwritten]

        def covered(i: int) -> bool:
            x, y, w, h, _ = (int(v) for v in self.scan.stats[i])
            return any(
                pl.inside((x + w / 2, y + h / 2), line.box, unit)
                and max(w, h) <= 1.6 * (line.box[3] - line.box[1])
                for line in printed
            )

        content: dict[str, Any] = {
            "row": cell.row,
            "col": cell.col,
            "text": "",
        }
        if cell.rowspan > 1:
            content["rowspan"] = cell.rowspan
        if cell.colspan > 1:
            content["colspan"] = cell.colspan
        rest = [i for i in ink if not covered(i)]
        largest = max((int(max(self.scan.stats[i][2:4])) for i in rest), default=0)
        if not written and largest < 0.45 * (cell.box[3] - cell.box[1]) / cell.rowspan:
            rest = []  # The tip of something drawn outside the table.
        if rest and largest >= 5 * unit:
            drawn = pl.bounds(self.scan, rest)
            misread = [
                line
                for line in printed
                if pl.inside(pl.center_of(line.box), drawn) and not line.bold
            ]
            if misread:
                # A few letters read in the middle of a signature.
                written += misread
                printed = [line for line in printed if line not in misread]
                rest = ink
        if printed:
            rows: list[list[TextLine]] = []
            for line in sorted(printed, key=lambda item: item.middle):
                height = line.box[3] - line.box[1]
                if rows and abs(rows[-1][-1].middle - line.middle) < 0.5 * height:
                    rows[-1].append(line)
                else:
                    rows.append([line])
            reading = [line for row in rows for line in sorted(row, key=lambda i: i.box[0])]
            content["text"] = " ".join(line.text for line in reading)
            content["words"] = _words(self.scan, reading)
            content["bold"] = all(line.bold for line in printed)
            left = min(line.box[0] for line in printed) - cell.box[0]
            right = cell.box[2] - max(line.box[2] for line in printed)
            span = cell.box[2] - cell.box[0]
            if abs(left - right) <= max(4 * unit, 0.06 * span) and left > 0.08 * span:
                content["align"] = "c"
            elif right < 12 * unit and left > 3 * right:
                content["align"] = "r"
            else:
                content["align"] = "l"
        if any(max(self.scan.stats[i][2], self.scan.stats[i][3]) >= 5 * unit for i in rest):
            content.update(self._image(rest, "manuscrito"))
            guess = " ".join(line.text for line in sorted(written, key=lambda i: i.box[0]))
            if guess:
                content["guess"] = guess
        elif written:
            content["text"] = " ".join([content["text"], *(line.text for line in written)]).strip()
            content["words"] = content.get("words", []) + _words(self.scan, written)
        return content

    def add_tables(self) -> None:
        for grid in self.scan.grids:
            self._split_between_cells(grid)
            ink = self._ink_by_cell(grid)
            cells = [
                self._cell_content(cell, ink.get(index, []))
                for index, cell in enumerate(grid.cells)
            ]
            _agree_on_bold(cells)
            width = grid.xs[-1] - grid.xs[0]
            rows = [["" for _ in grid.xs[1:]] for _ in grid.ys[1:]]
            for content in cells:
                rows[content["row"]][content["col"]] = content["text"] or content.get("guess", "")
            heights = sorted(b - a for a, b in zip(grid.ys, grid.ys[1:], strict=False))
            self.blocks.append(
                Block(
                    id="",
                    type=BlockType.TABLE,
                    text="\n".join(" | ".join(row) for row in rows),
                    bbox=self._bbox(grid.box),
                    source=BlockSource.OCR,
                    data={
                        "rows": rows,
                        "grid": {
                            "columns": [
                                round((b - a) / width, 4)
                                for a, b in zip(grid.xs, grid.xs[1:], strict=False)
                            ],
                            "row_height": round(heights[len(heights) // 2] / self.scan.unit, 1),
                            "row_heights": [
                                round((b - a) / self.scan.unit, 1)
                                for a, b in zip(grid.ys, grid.ys[1:], strict=False)
                            ],
                            "cells": cells,
                        },
                    },
                )
            )
            self.lines = [
                line for line in self.lines if not pl.inside(pl.center_of(line.box), grid.box)
            ]

    # Signatures and drawings --------------------------------------------------

    def add_drawings(self) -> None:
        unit = self.scan.unit
        printed = [line for line in self.lines if not line.handwritten]
        found = pl.drawings(self.scan, [line.box for line in printed])
        found = self._add_signatures(found)
        for box, ids in found:
            self.lines = [
                line
                for line in self.lines
                if not (
                    pl.inside(pl.center_of(line.box), box)
                    and (line.handwritten or line.score < 0.9)
                )
            ]
            self.blocks.append(
                Block(
                    id="",
                    type=BlockType.FIGURE,
                    bbox=self._bbox(box),
                    source=BlockSource.OCR,
                    data={**self._image(ids, "imagen"), "inline": True},
                )
            )
        for line in [line for line in self.lines if line.handwritten and line.score < 0.9]:
            ids = [
                i
                for i in pl.components_in(self.scan, line.box)
                if self.scan.stats[i][4] >= (0.7 * unit) ** 2
            ]
            if not ids:
                continue
            self.lines.remove(line)
            self.blocks.append(
                Block(
                    id="",
                    type=BlockType.FIGURE,
                    bbox=self._bbox(line.box),
                    source=BlockSource.OCR,
                    data={**self._image(ids, "manuscrito"), "inline": True, "guess": line.text},
                )
            )

    def _read_again(self, line: TextLine) -> None:
        """Repeat a doubtful label with some margin: a stamp can hide its start."""

        if line.score >= 0.995:
            return
        x0, y0, x1, y1 = (int(value) for value in line.box)
        margin = int(8 * self.scan.unit)
        text, score = self.read((max(0, x0 - margin), y0, x1 + margin, y1))
        if score >= 0.9 and len(text) >= len(line.text):
            line.text, line.score, line.words = text, score, []

    def _labels_under(self, rule: pl.Box) -> list[TextLine]:
        unit = self.scan.unit
        labels: list[TextLine] = []
        bottom = float(rule[3])
        for line in sorted(self.lines, key=lambda item: item.middle):
            height = line.box[3] - line.box[1]
            if (
                line.middle > rule[1]
                and line.box[1] - bottom <= (12 * unit if not labels else 0.8 * height)
                and line.box[0] >= rule[0] - 12 * unit
                and line.box[2] <= rule[2] + 12 * unit
            ):
                labels.append(line)
                bottom = line.box[3]
        return labels if len(labels) <= 5 else []

    def _add_signatures(
        self, found: list[tuple[pl.Box, list[int]]]
    ) -> list[tuple[pl.Box, list[int]]]:
        """Signature lines with what is signed above and the name printed below."""

        unit = self.scan.unit
        signed: list[tuple[pl.Box, dict[str, Any]]] = []
        for rule in self.scan.rules:
            if not 60 * unit <= rule[2] - rule[0] <= 320 * unit:
                continue
            underlined = any(
                0 <= rule[1] - line.box[3] + 5 * unit <= 9 * unit
                and line.box[0] >= rule[0] - 6 * unit
                and line.box[2] <= rule[2] + 6 * unit
                and line.middle < rule[1]
                for line in self.lines
                if not line.handwritten
            )
            labels = self._labels_under(rule)
            if underlined or not labels:
                continue
            above = [
                item
                for item in found
                if item[0][0] < rule[2]
                and item[0][2] > rule[0]
                and rule[1] - 90 * unit < item[0][3]
                and item[0][1] < rule[3] + 10 * unit
            ]
            ink = [i for _, ids in above for i in ids]
            for line in labels:
                self._read_again(line)
            entry: dict[str, Any] = {
                "label": [line.text for line in labels],
                "words": _words(self.scan, labels),
                "line": round((rule[2] - rule[0]) / unit, 1),
                "x": round(rule[0] / unit, 1),
            }
            boxes: list[tuple[float, float, float, float]] = [rule, *(line.box for line in labels)]
            if above:
                around = [
                    (int(b[0]), int(b[1]), int(b[2]), int(b[3]))
                    for b in (line.box for line in labels)
                ]
                for box, _ in above:
                    ink = pl.fill(self.scan, box, ink, around)
                ink = [
                    i
                    for i in ink
                    if not any(
                        pl.inside(self.scan.centers[i], b)
                        and max(self.scan.stats[i][2], self.scan.stats[i][3]) <= 1.6 * (b[3] - b[1])
                        for b in around
                    )
                ]
                entry.update(self._image(ink, "firma"))
                self.lines = [
                    line
                    for line in self.lines
                    if line in labels
                    or not any(pl.inside(pl.center_of(line.box), box) for box, _ in above)
                ]
                boxes.extend(box for box, _ in above)
                found = [item for item in found if item not in above]
            box = (
                int(min(b[0] for b in boxes)),
                int(min(b[1] for b in boxes)),
                int(max(b[2] for b in boxes)),
                int(max(b[3] for b in boxes)),
            )
            self.lines = [line for line in self.lines if line not in labels]
            signed.append((box, {**entry, "rule": rule[1]}))

        rows: list[list[tuple[pl.Box, dict[str, Any]]]] = []
        for item in sorted(signed, key=lambda s: s[1]["rule"]):
            if rows and item[1]["rule"] - rows[-1][-1][1]["rule"] <= 30 * unit:
                rows[-1].append(item)
            else:
                rows.append([item])
        for row in rows:
            row.sort(key=lambda s: s[1]["x"])
            entries = [
                {key: value for key, value in entry.items() if key not in {"rule", "x"}}
                for _, entry in row
            ]
            box = (
                min(b[0] for b, _ in row),
                min(b[1] for b, _ in row),
                max(b[2] for b, _ in row),
                max(b[3] for b, _ in row),
            )
            self.blocks.append(
                Block(
                    id="",
                    type=BlockType.FIGURE,
                    text="\n".join(" ".join(entry["label"]) for entry in entries),
                    bbox=self._bbox(box),
                    source=BlockSource.OCR,
                    data={"signatures": entries},
                )
            )
        return found


__all__ = ["PageBuilder", "TextLine"]
