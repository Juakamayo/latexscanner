"""Visual structure of a scanned page: tables, rules, handwriting and drawings.

OCR only returns lines of text. This module looks at the image itself to find
what gives a document its shape, and to tell print from handwriting: a name or
a number read wrongly from handwriting is worse than an image of the original.

Everything runs locally with OpenCV, which RapidOCR already requires. Boxes are
in pixels of the working image; ``Scan.unit`` is the number of pixels per point.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

Box = tuple[int, int, int, int]
Array = Any

_MAX_SKEW = 4.0


@dataclass
class Cell:
    row: int
    col: int
    rowspan: int
    colspan: int
    box: Box


@dataclass
class Grid:
    xs: list[int]
    ys: list[int]
    cells: list[Cell]

    @property
    def box(self) -> Box:
        return self.xs[0], self.ys[0], self.xs[-1], self.ys[-1]


@dataclass
class Shape:
    """Statistics of the letters of one OCR line."""

    height: float = 0.0
    #: Height of the capitals and ascenders, which tells the font size.
    tall: float = 0.0
    spread: float = 0.0
    wobble: float = 0.0
    stroke: float = 0.0


@dataclass
class Scan:
    """A deskewed page with its ink split into rules and everything else."""

    image: Array
    unit: float
    angle: float
    ink: Array
    labels: Array
    #: One row per component: x, y, width, height, area.
    stats: Array
    centers: Array
    grids: list[Grid] = field(default_factory=list)
    rules: list[Box] = field(default_factory=list)


def _flatten_light(gray: Array) -> Array:
    """Remove shadows and yellowed paper by dividing by the local paper tone."""

    height, width = gray.shape
    rows, cols = 12, 9
    paper = np.array(
        [
            [
                np.percentile(
                    gray[
                        height * r // rows : height * (r + 1) // rows,
                        width * c // cols : width * (c + 1) // cols,
                    ],
                    90,
                )
                for c in range(cols)
            ]
            for r in range(rows)
        ],
        dtype=np.float32,
    )
    # A tile full of ink is not paper: never go far below the page tone.
    paper = np.maximum(paper, np.median(paper) * 0.6)
    smooth = cv2.resize(cv2.GaussianBlur(paper, (3, 3), 0), (width, height))
    return np.clip(gray / np.maximum(smooth, 1) * 255, 0, 255).astype(np.uint8)


def _binarize(image: Array) -> Array:
    gray = _flatten_light(cv2.cvtColor(image, cv2.COLOR_RGB2GRAY))
    threshold, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return (gray < min(max(threshold, 110), 200)).astype(np.uint8)


def _rotate(image: Array, angle: float, border: Any) -> Array:
    height, width = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1.0)
    return cv2.warpAffine(
        image, matrix, (width, height), flags=cv2.INTER_LINEAR, borderValue=border
    )


def estimate_skew(ink: Array) -> float:
    """Angle, in degrees, that makes the lines of text horizontal."""

    scale = 900 / max(ink.shape)
    small = cv2.resize(ink * 255, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)

    def sharpness(angle: float) -> float:
        profile = _rotate(small, angle, 0).sum(axis=1, dtype=np.float64)
        return float(np.square(np.diff(profile)).sum())

    best = max(np.arange(-_MAX_SKEW, _MAX_SKEW + 0.1, 0.5), key=sharpness)
    best = max(np.arange(best - 0.4, best + 0.41, 0.1), key=sharpness)
    return float(best) if sharpness(best) > 1.02 * sharpness(0.0) else 0.0


def rotate_page(image: Array, angle: float) -> Array:
    return image if abs(angle) < 0.05 else _rotate(image, angle, (255, 255, 255))


def _components(mask: Array) -> tuple[Array, Array, Array]:
    _, labels, stats, centers = cv2.connectedComponentsWithStats(mask, connectivity=8)
    return labels, stats, centers


def _boxes(mask: Array) -> list[Box]:
    _, stats, _ = _components(mask)
    return [(int(x), int(y), int(x + w), int(y + h)) for x, y, w, h, _ in stats[1:]]


def _strokes(ink: Array, unit: float) -> tuple[Array, Array]:
    """Masks of the long thin horizontal and vertical lines."""

    masks = []
    for horizontal, length in ((True, 30), (False, 14)):
        size = max(3, int(length * unit))
        kernel = np.ones((1, size) if horizontal else (size, 1), np.uint8)
        # Bridge the gaps that scanning leaves in a thin line.
        bridge = np.ones((1, 5) if horizontal else (5, 1), np.uint8)
        mask = cv2.morphologyEx(cv2.dilate(ink, bridge), cv2.MORPH_OPEN, kernel) & ink
        labels, stats, _ = _components(mask)
        thick = stats[:, 3] if horizontal else stats[:, 2]
        long = stats[:, 2] if horizontal else stats[:, 3]
        # Slanted or broken lines stay thin compared with their length.
        keep = (thick <= np.maximum(4 * unit, long * 0.03)) & (long >= 6 * unit)
        keep[0] = False
        masks.append(keep[labels].astype(np.uint8))
    return masks[0], masks[1]


def _positions(lines: Iterable[tuple[float, int]], tolerance: float) -> list[int]:
    """Distinct positions of ``(position, length)`` lines, trusting the longest."""

    kept: list[float] = []
    for position, _ in sorted(lines, key=lambda line: -line[1]):
        if all(abs(position - other) > tolerance for other in kept):
            kept.append(position)
    return sorted(round(position) for position in kept)


def _is_straight(part: Array, unit: float) -> bool:
    """Whether a straight line crosses ``part`` from left to right."""

    if part.size == 0:
        return True
    thickness = max(2, round(unit))
    return any(
        float(part[top : top + thickness].any(axis=0).mean()) > 0.9
        for top in range(max(1, len(part) - thickness + 1))
    )


def _find_grid(box: Box, rows: Array, cols: Array, unit: float) -> Grid | None:
    x0, y0, x1, y1 = box
    sub_h, sub_v = rows[y0:y1, x0:x1], cols[y0:y1, x0:x1]
    ys = _positions((((b[1] + b[3]) / 2 + y0, b[2] - b[0]) for b in _boxes(sub_h)), 5 * unit)
    xs = _positions((((b[0] + b[2]) / 2 + x0, b[3] - b[1]) for b in _boxes(sub_v)), 5 * unit)
    near = max(2, int(3 * unit))

    def vertical(row: int, col: int) -> bool:
        part = cols[ys[row] + near : ys[row + 1] - near, max(0, xs[col] - near) : xs[col] + near]
        return _is_straight(part.T, unit)

    def horizontal(row: int, col: int) -> bool:
        part = rows[max(0, ys[row] - near) : ys[row] + near, xs[col] + near : xs[col + 1] - near]
        return _is_straight(part, unit)

    # Pen strokes also look like lines, but do not reach from one line to the next.
    changed = True
    while changed and len(xs) > 1 and len(ys) > 1:
        changed = False
        for col in range(len(xs)):
            if not any(vertical(row, col) for row in range(len(ys) - 1)):
                del xs[col]
                changed = True
                break
        for row in range(len(ys)):
            if not any(horizontal(row, col) for col in range(len(xs) - 1)):
                del ys[row]
                changed = True
                break
    if len(ys) > 3:
        # The straight strokes of a written name cross one row at most.
        xs = [
            x
            for col, x in enumerate(xs)
            if col in {0, len(xs) - 1} or sum(vertical(row, col) for row in range(len(ys) - 1)) > 1
        ]
    height, width = len(ys) - 1, len(xs) - 1
    if height < 1 or width < 1 or height * width < 2:
        return None
    if xs[-1] - xs[0] < 60 * unit or ys[-1] - ys[0] < 14 * unit:
        return None

    cells: list[Cell] = []
    used: set[tuple[int, int]] = set()
    for row in range(height):
        for col in range(width):
            if (row, col) in used:
                continue
            colspan = 1
            while col + colspan < width and not vertical(row, col + colspan):
                colspan += 1
            rowspan = 1
            while (
                row + rowspan < height
                and not any(horizontal(row + rowspan, c) for c in range(col, col + colspan))
                and not any(vertical(row + rowspan, c) for c in range(col + 1, col + colspan))
            ):
                rowspan += 1
            span = {(r, c) for r in range(row, row + rowspan) for c in range(col, col + colspan)}
            if span & used:
                return None
            used |= span
            cells.append(
                Cell(
                    row,
                    col,
                    rowspan,
                    colspan,
                    (xs[col], ys[row], xs[col + colspan], ys[row + rowspan]),
                )
            )
    return Grid(xs, ys, cells) if len(cells) > 1 else None


def analyze(image: Array, unit: float) -> Scan:
    """Deskew a page and find its tables and rules."""

    ink = _binarize(image)
    angle = estimate_skew(ink)
    if abs(angle) >= 0.05:
        image = rotate_page(image, angle)
        ink = _binarize(image)

    rows, cols = _strokes(ink, unit)
    joined = cv2.dilate(rows | cols, np.ones((5, 5), np.uint8))
    grids: list[Grid] = []
    for box in _boxes(joined):
        if box[2] - box[0] >= 60 * unit and box[3] - box[1] >= 14 * unit:
            grid = _find_grid(box, rows, cols, unit)
            if grid is not None:
                grids.append(grid)

    margin = 4 * unit
    rules = [
        box
        for box in _boxes(cv2.dilate(rows, np.ones((3, 15), np.uint8)))
        if box[2] - box[0] >= 60 * unit
        and box[3] - box[1] <= max(4 * unit, 0.02 * (box[2] - box[0]))
        and not any(inside(center_of(box), g.box, margin) for g in grids)
    ]
    # Only what belongs to a table or a rule: a signature also has straight strokes.
    known = np.zeros_like(ink)
    near = max(2, int(3 * unit))
    for grid in grids:
        x0, y0, x1, y1 = grid.box
        for y in grid.ys:
            band = np.s_[max(0, y - near) : y + near, max(0, x0 - near) : x1 + near]
            known[band] |= rows[band]
        for x in grid.xs:
            band = np.s_[max(0, y0 - near) : y1 + near, max(0, x - near) : x + near]
            known[band] |= cols[band]
    for x0, y0, x1, y1 in rules:
        known[y0:y1, x0:x1] |= rows[y0:y1, x0:x1]
    lines = cv2.dilate(known, np.ones((3, 3), np.uint8))
    rest = np.where(lines > 0, 0, ink).astype(np.uint8)
    labels, stats, centers = _components(rest)
    return Scan(image, unit, angle, rest, labels, stats, centers, grids, rules)


def center_of(box: tuple[float, float, float, float]) -> tuple[float, float]:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def inside(
    point: tuple[float, float], box: tuple[float, float, float, float], margin: float = 0
) -> bool:
    return (
        box[0] - margin <= point[0] <= box[2] + margin
        and box[1] - margin <= point[1] <= box[3] + margin
    )


def components_in(scan: Scan, box: tuple[float, float, float, float]) -> list[int]:
    """Components whose center lies in ``box``, without the background."""

    x, y = scan.centers[:, 0], scan.centers[:, 1]
    found = (x >= box[0]) & (x <= box[2]) & (y >= box[1]) & (y <= box[3])
    found[0] = False
    return [int(i) for i in np.flatnonzero(found)]


def _uneven_signs(text: str) -> int:
    """How many printed signs are out of line with the rest: accents, tails, brackets."""

    accented = sum(char.isupper() and len(unicodedata.normalize("NFD", char)) > 1 for char in text)
    pieces = {"%": 3, "\u00ba": 2, "\u00b0": 2, "\u00aa": 2, "\u2116": 2}
    odd = "QJgjpqy+()[]{}/\\|$@&#;" + "".join(pieces)
    return accented + sum(pieces.get(char, 1) for char in text if char in odd)


def measure(scan: Scan, box: tuple[float, float, float, float], text: str = "") -> Shape:
    """Regularity of the letters in ``box``, leaving out the uneven signs of ``text``."""

    ids = components_in(scan, box)
    stats = scan.stats[ids]
    stats = stats[stats[:, 3] > 1.5 * scan.unit]
    if len(stats) == 0:
        return Shape()
    # A signature crossing the line is not one of its letters.
    ids = [i for i in ids if scan.stats[i][3] <= 2.2 * np.median(stats[:, 3])]
    stats = stats[stats[:, 3] <= 2.2 * np.median(stats[:, 3])]
    top = np.percentile(stats[:, 3], 80)
    letters = stats[stats[:, 3] > 0.45 * top]
    heights = letters[:, 3].astype(float)
    bottoms = (letters[:, 1] + letters[:, 3]).astype(float)
    if len(letters) > 2:
        middles = letters[:, 0] + letters[:, 2] / 2
        bottoms = bottoms - np.polyval(np.polyfit(middles, bottoms, 1), middles)
    else:
        bottoms = bottoms - bottoms.mean()
    x0, y0, x1, y1 = (max(0, int(v)) for v in box)
    part = np.isin(scan.labels[y0:y1, x0:x1], ids).astype(np.uint8)
    contours, _ = cv2.findContours(part, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    perimeter = sum(cv2.arcLength(c, True) for c in contours)
    height = float(np.percentile(heights, 80))
    even = heights
    if odd := _uneven_signs(text):
        strange = np.maximum(
            np.abs(heights - np.median(heights)), np.abs(bottoms - np.median(bottoms))
        )
        keep = np.argsort(strange, kind="stable")[: max(1, len(heights) - odd)]
        even, bottoms = heights[keep], bottoms[keep] - np.median(bottoms[keep])
        if len(even) < 3:
            even, bottoms = even[:1], np.zeros(1)
    return Shape(
        height=height / scan.unit,
        tall=float(np.percentile(heights, 90)) / scan.unit,
        spread=float(even.std() / even.mean()),
        wobble=float(np.median(np.abs(bottoms)) / height),
        stroke=2 * float(part.sum()) / max(perimeter, 1.0) / scan.unit,
    )


def is_handwritten(text: str, score: float, shape: Shape, strict: bool) -> bool:
    """Whether a line looks written by hand (or is too uncertain to trust).

    ``strict`` applies inside table cells, where print is short and regular and
    where forms are filled in.
    """

    letters = [char for char in text if char.isalnum()]
    thin = shape.stroke < 0.135 * shape.height
    if len(letters) < 3:
        return score < 0.9 and (thin or shape.wobble > 0.055 or shape.spread > 0.3)
    if score < 0.8:
        return True
    signs = 0
    if not any(char.islower() for char in letters):
        # Capitals and digits of a typeface are all equally tall.
        signs += 2 if shape.spread > 0.075 else 0
    elif shape.spread > 0.28:
        signs += 1
    signs += shape.wobble > 0.055
    signs += thin
    if strict and score < 0.96:
        return signs > 0
    return signs + (score < 0.93) > 1


def drawings(
    scan: Scan, text_boxes: list[tuple[float, float, float, float]]
) -> list[tuple[Box, list[int]]]:
    """Signatures, stamps, logos and pictures: large ink that is not text."""

    unit = scan.unit
    height, width = scan.ink.shape
    stats = scan.stats
    is_text = np.zeros(len(stats), bool)
    for box in text_boxes:
        ids = components_in(scan, box)
        limit = 1.6 * (box[3] - box[1])
        for i in ids:
            is_text[i] = is_text[i] or max(stats[i][2], stats[i][3]) <= limit
    in_grid = np.zeros(len(stats), bool)
    for grid in scan.grids:
        in_grid[components_in(scan, grid.box)] = True

    free = ~is_text & ~in_grid
    free[0] = False
    seeds = free & (np.maximum(stats[:, 2], stats[:, 3]) >= 18 * unit)
    if not seeds.any():
        return []
    reach = 2 * int(5 * unit) + 1
    zones, _, _ = _components(
        cv2.dilate(seeds[scan.labels].astype(np.uint8), np.ones((reach, reach), np.uint8))
    )
    members: dict[int, list[int]] = {}
    for i in (int(value) for value in np.flatnonzero(free)):
        x, y = scan.centers[i]
        zone = int(zones[min(int(y), height - 1), min(int(x), width - 1)])
        if zone:
            members.setdefault(zone, []).append(i)

    found: list[tuple[Box, list[int]]] = []
    for ids in members.values():
        box = bounds(scan, ids)
        w, h = box[2] - box[0], box[3] - box[1]
        at_edge = box[0] <= 2 or box[1] <= 2 or box[2] >= width - 2 or box[3] >= height - 2
        if min(w, h) < 9 * unit or (
            at_edge and (min(w, h) < 25 * unit or w * h > 0.5 * width * height)
        ):
            continue  # Scratches and the shadow of the scanner's edge.
        found.append((box, ids))
    return found


def fill(scan: Scan, box: Box, ids: list[int], text: list[Box]) -> list[int]:
    """Add the small pieces inside a drawing, except those of the text around it."""

    extra = [
        i
        for i in components_in(scan, box)
        if i not in ids and not any(inside(scan.centers[i], other) for other in text)
    ]
    return ids + extra


def bounds(scan: Scan, ids: list[int]) -> Box:
    part = scan.stats[ids]
    return (
        int(part[:, 0].min()),
        int(part[:, 1].min()),
        int((part[:, 0] + part[:, 2]).max()),
        int((part[:, 1] + part[:, 3]).max()),
    )


def without_specks(scan: Scan, ids: list[int], reach: float = 9) -> list[int]:
    """Drop small marks that are not beside the main ink."""

    size = np.maximum(scan.stats[ids, 2], scan.stats[ids, 3])
    large = [i for i, value in zip(ids, size, strict=True) if value >= 5 * scan.unit]
    if not large:
        return ids
    distance = reach * scan.unit
    kept = []
    for i, value in zip(ids, size, strict=True):
        x, y, w, h, _ = scan.stats[i]
        near = any(
            i != j
            and x - distance <= scan.stats[j][0] + scan.stats[j][2]
            and x + w + distance >= scan.stats[j][0]
            and y - distance <= scan.stats[j][1] + scan.stats[j][3]
            and y + h + distance >= scan.stats[j][1]
            for j in (large if value < 5 * scan.unit else ids)
        )
        if near or value >= 9 * scan.unit:
            kept.append(i)
    return kept or ids


def cut_out(scan: Scan, ids: list[int], sharp: Callable[[], tuple[Array, float]]) -> Array:
    """Original pixels of some components on white, without lines or nearby text."""

    x0, y0, x1, y1 = bounds(scan, ids)
    pad = int(2 * scan.unit)
    x0, y0 = max(0, x0 - pad), max(0, y0 - pad)
    x1, y1 = min(scan.ink.shape[1], x1 + pad), min(scan.ink.shape[0], y1 + pad)
    mask: Array = np.isin(scan.labels[y0:y1, x0:x1], ids).astype(np.uint8)
    # Closing recovers the strokes cut by the line that was removed.
    gap = max(3, int(2.5 * scan.unit))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((gap, 3), np.uint8))
    mask = cv2.dilate(mask, np.ones((3, 3), np.uint8))
    page, factor = sharp()
    crop = page[
        round(y0 * factor) : round(y1 * factor), round(x0 * factor) : round(x1 * factor)
    ].copy()
    mask = cv2.resize(mask, (crop.shape[1], crop.shape[0]), interpolation=cv2.INTER_NEAREST)
    # Transparent paper: a signature may run over the lines around it.
    light = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY).astype(np.float32)
    paper = max(float(np.percentile(light, 90)), 128.0) if (mask == 0).any() else 255.0
    alpha = np.clip((paper - light) / (0.75 * paper) * 255, 0, 255).astype(np.uint8)
    alpha[mask == 0] = 0
    return np.dstack([crop, alpha])


__all__ = [
    "Box",
    "Cell",
    "Grid",
    "Scan",
    "Shape",
    "analyze",
    "bounds",
    "center_of",
    "components_in",
    "cut_out",
    "drawings",
    "fill",
    "inside",
    "is_handwritten",
    "measure",
    "rotate_page",
    "without_specks",
]
