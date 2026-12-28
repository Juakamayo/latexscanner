"""Benchmark metrics with explicit, versioned definitions.

``cer_v1``
    Levenshtein distance over code points between the content text of each page
    and its ground truth, after NFC normalisation and whitespace collapsing
    (case-sensitive). Running headers, footers and page numbers are excluded.
    The headline value is the micro average: total edits / reference characters.
``teds_struct_v1``
    ``1 - tree_edit_distance / max(nodes)`` over ``table > row > cell`` trees,
    ignoring cell text. Two cells are equal when their spans are equal; section
    wrappers (``thead``/``tbody``/``tfoot``) and the ``th``/``td`` distinction
    are ignored because not every engine reports them. The headline value is the
    mean over ground-truth tables; a missed table scores 0. Spurious tables do
    not lower this value: their text already counts as edits in ``cer_v1``.
``compile_offline_v1``
    Share of documents whose ``.tex`` compiles with Tectonic using only the
    local cache, with the product's autofix. Without Tectonic or a warm cache
    the metric is ``not_run``, never 0 %.
``spp_v1``
    Conversion seconds per page, without Tectonic. Each repetition yields the
    median across fixtures; the headline value is the median of repetitions.

A document that could not be converted (``None``) is scored as empty output
rather than dropped, so failures can never improve a result.
"""

from __future__ import annotations

import time
import unicodedata
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from html.parser import HTMLParser
from pathlib import Path
from statistics import fmean, median
from typing import Literal

from pydantic import BaseModel

from latexscanner.benchmark.fixtures import GroundTruth, TruthBlock
from latexscanner.errors import VerificationError
from latexscanner.ir.schema import Block, BlockType, Document
from latexscanner.verify import VerifyResult, find_tectonic, tex_cache_status, verify_tex

METRIC_VERSIONS = {
    "cer": "cer_v1",
    "teds_struct": "teds_struct_v1",
    "compile_offline": "compile_offline_v1",
    "seconds_per_page": "spp_v1",
}

_PAGE_FURNITURE = {BlockType.HEADER, BlockType.FOOTER, BlockType.PAGE_NUMBER}


# --------------------------------------------------------------------- results


class CerBreakdownItem(BaseModel):
    fixture_id: str
    page: int
    edits: int
    reference_chars: int
    #: ``None`` when the reference page is empty (the ratio is undefined).
    cer: float | None


class CerMetric(BaseModel):
    status: Literal["measured", "not_run"]
    value: float | None = None
    not_run_reason: str | None = None
    breakdown: list[CerBreakdownItem] = []


class TedsBreakdownItem(BaseModel):
    fixture_id: str
    page: int
    table_index: int
    value: float | None


class TedsMetric(BaseModel):
    status: Literal["measured", "not_run", "not_applicable"]
    value: float | None = None
    table_count: int = 0
    not_run_reason: str | None = None
    breakdown: list[TedsBreakdownItem] = []


class CompileMetric(BaseModel):
    status: Literal["measured", "not_run"]
    percent: float | None = None
    compiled: int = 0
    total: int = 0
    tectonic_available: bool = False
    not_run_reason: str | None = None


class SpeedMetric(BaseModel):
    status: Literal["measured", "not_run"]
    median: float | None = None
    min: float | None = None
    max: float | None = None
    samples: list[float] = []
    pages: int = 0
    warmup_runs: int = 0
    not_run_reason: str | None = None


# ---------------------------------------------------------------------- tables


@dataclass(frozen=True)
class Node:
    """Ordered tree node; ``label`` carries the tag and the cell spans."""

    label: tuple[str, int, int]
    children: tuple[Node, ...] = ()


@dataclass
class _Cell:
    colspan: int = 1
    rowspan: int = 1
    text: list[str] = field(default_factory=list)


def _span(attrs: Mapping[str, str | None], name: str) -> int:
    value = attrs.get(name) or ""
    return max(1, int(value)) if value.isascii() and value.isdigit() else 1


class _TableParser(HTMLParser):
    """Reads the first table; the text of nested tables belongs to their cell."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[_Cell]] = []
        self._depth = 0
        self._closed = False
        self._cell: _Cell | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table":
            self._depth += 1
        if self._closed or self._depth != 1:
            return
        if tag == "tr":
            self.rows.append([])
            self._cell = None
        elif tag in {"td", "th"}:
            if not self.rows:
                self.rows.append([])
            values = dict(attrs)
            self._cell = _Cell(_span(values, "colspan"), _span(values, "rowspan"))
            self.rows[-1].append(self._cell)
        elif tag == "br" and self._cell is not None:
            self._cell.text.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag == "table" and self._depth:
            self._depth -= 1
            self._closed = self._closed or self._depth == 0
        elif tag in {"td", "th", "tr"} and self._depth == 1:
            self._cell = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None and not self._closed:
            self._cell.text.append(data)


def _html_rows(markup: str) -> list[list[_Cell]]:
    parser = _TableParser()
    parser.feed(markup)
    parser.close()
    return parser.rows


def _table_cells(html: str | None, rows: Sequence[Sequence[str]] | None) -> list[list[_Cell]]:
    """Cells of a table, preferring HTML because plain rows cannot express spans."""

    if html:
        parsed = _html_rows(html)
        if parsed:
            return parsed
    return [[_Cell(text=[text]) for text in row] for row in rows or ()]


def _cells_text(rows: list[list[_Cell]]) -> str:
    return " ".join("".join(cell.text) for row in rows for cell in row)


def _cells_tree(rows: list[list[_Cell]]) -> Node:
    return Node(
        ("table", 1, 1),
        tuple(
            Node(
                ("tr", 1, 1),
                tuple(Node(("cell", cell.colspan, cell.rowspan)) for cell in row),
            )
            for row in rows
        ),
    )


def _block_cells(block: Block) -> list[list[_Cell]]:
    html = block.data.get("html")
    rows = block.data.get("rows")
    return _table_cells(
        html if isinstance(html, str) else None, rows if isinstance(rows, list) else None
    )


def _postorder(root: Node) -> tuple[list[Node], list[int]]:
    """Nodes in postorder and, for each, the index of its leftmost leaf."""

    nodes: list[Node] = []
    leftmost: list[int] = []

    def visit(node: Node) -> int:
        first: int | None = None
        for child in node.children:
            leaf = visit(child)
            first = leaf if first is None else first
        own = len(nodes) if first is None else first
        nodes.append(node)
        leftmost.append(own)
        return own

    visit(root)
    return nodes, leftmost


def tree_edit_distance(left: Node, right: Node) -> int:
    """Zhang-Shasha ordered tree edit distance with unit costs."""

    a, a_leaf = _postorder(left)
    b, b_leaf = _postorder(right)
    # Keyroots: the highest node for every distinct leftmost leaf.
    a_roots = sorted({leaf: index for index, leaf in enumerate(a_leaf)}.values())
    b_roots = sorted({leaf: index for index, leaf in enumerate(b_leaf)}.values())
    trees = [[0] * len(b) for _ in a]

    for i in a_roots:
        for j in b_roots:
            a0, b0 = a_leaf[i], b_leaf[j]
            forest = [[0] * (j - b0 + 2) for _ in range(i - a0 + 2)]
            for x in range(1, i - a0 + 2):
                forest[x][0] = x
            for y in range(1, j - b0 + 2):
                forest[0][y] = y
            for x in range(1, i - a0 + 2):
                node_a = a0 + x - 1
                for y in range(1, j - b0 + 2):
                    node_b = b0 + y - 1
                    edit = min(forest[x - 1][y], forest[x][y - 1]) + 1
                    if a_leaf[node_a] == a0 and b_leaf[node_b] == b0:
                        rename = a[node_a].label != b[node_b].label
                        forest[x][y] = min(edit, forest[x - 1][y - 1] + rename)
                        trees[node_a][node_b] = forest[x][y]
                    else:
                        before = forest[a_leaf[node_a] - a0][b_leaf[node_b] - b0]
                        forest[x][y] = min(edit, before + trees[node_a][node_b])
    return trees[-1][-1]


def _node_count(node: Node) -> int:
    return 1 + sum(_node_count(child) for child in node.children)


def _similarity(reference: Node, predicted: Node) -> float:
    size = max(_node_count(reference), _node_count(predicted))
    return 1.0 - tree_edit_distance(reference, predicted) / size


def teds_struct(reference_html: str, predicted_html: str) -> float:
    """TEDS-Struct similarity in ``[0, 1]`` between two HTML tables."""

    return _similarity(
        _cells_tree(_html_rows(reference_html)), _cells_tree(_html_rows(predicted_html))
    )


def _match_tables(reference: list[Node], predicted: list[Node]) -> list[float]:
    """Best order-preserving pairing, so one spurious table does not shift the rest."""

    @cache
    def best(i: int, j: int) -> tuple[float, tuple[float, ...]]:
        if i == len(reference):
            return 0.0, ()
        missed_total, missed = best(i + 1, j)
        option = (missed_total, (0.0, *missed))
        if j < len(predicted):
            score = _similarity(reference[i], predicted[j])
            rest_total, rest = best(i + 1, j + 1)
            option = max(option, best(i, j + 1), (score + rest_total, (score, *rest)))
        return option

    return list(best(0, 0)[1])


# ------------------------------------------------------------------------ text


def normalize_text(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def edit_distance(left: str, right: str) -> int:
    """Levenshtein distance over code points (Myers/Hyyrö bit-parallel algorithm)."""

    if not left or not right:
        return len(left) + len(right)
    positions: dict[str, int] = {}
    for index, char in enumerate(left):
        positions[char] = positions.get(char, 0) | (1 << index)
    mask = (1 << len(left)) - 1
    last = 1 << (len(left) - 1)
    increases, decreases, score = mask, 0, len(left)
    for char in right:
        equal = positions.get(char, 0)
        vertical = equal | decreases
        horizontal = (((equal & increases) + increases) ^ increases) | equal
        up = decreases | (~(horizontal | increases) & mask)
        down = increases & horizontal
        score += bool(up & last) - bool(down & last)
        up = (up << 1) | 1
        down <<= 1
        increases = (down | ~(vertical | up)) & mask
        decreases = up & vertical & mask
    return score


def _truth_text(block: TruthBlock) -> str:
    if block.text is not None:
        return block.text
    if block.type == "table":
        return _cells_text(_table_cells(block.html, block.rows))
    return block.latex or ""


def _block_text(block: Block) -> str:
    if block.type is BlockType.TABLE:
        # Docling stores Markdown in ``text``; its pipes and rules are not content.
        return _cells_text(_block_cells(block)) or block.text
    return block.text


def _document_blocks(document: Document | None) -> dict[int, list[Block]]:
    """Content blocks in reading order, keyed by 1-based page number."""

    if document is None:
        return {}
    return {
        page.index + 1: [block for block in page.blocks if block.type not in _PAGE_FURNITURE]
        for page in document.pages
    }


# --------------------------------------------------------------------- metrics

type Evaluation = tuple[GroundTruth, Document | None]


def cer_metric(evaluations: Iterable[Evaluation]) -> CerMetric:
    breakdown: list[CerBreakdownItem] = []
    for truth, document in evaluations:
        predicted = _document_blocks(document)
        expected = {page.page: page.blocks for page in truth.pages}
        for number in sorted(expected.keys() | predicted.keys()):
            reference = normalize_text(" ".join(map(_truth_text, expected.get(number, []))))
            hypothesis = normalize_text(" ".join(map(_block_text, predicted.get(number, []))))
            edits = edit_distance(reference, hypothesis)
            breakdown.append(
                CerBreakdownItem(
                    fixture_id=truth.fixture_id,
                    page=number,
                    edits=edits,
                    reference_chars=len(reference),
                    cer=edits / len(reference) if reference else None,
                )
            )
    total = sum(item.reference_chars for item in breakdown)
    if not total:
        return CerMetric(status="not_run", not_run_reason="no_reference_text", breakdown=breakdown)
    return CerMetric(
        status="measured",
        value=sum(item.edits for item in breakdown) / total,
        breakdown=breakdown,
    )


def teds_struct_metric(evaluations: Iterable[Evaluation]) -> TedsMetric:
    breakdown: list[TedsBreakdownItem] = []
    scores: list[float] = []
    for truth, document in evaluations:
        predicted = _document_blocks(document)
        for page in truth.pages:
            reference = [
                _cells_tree(_table_cells(block.html, block.rows))
                for block in page.blocks
                if block.type == "table"
            ]
            found = [
                _cells_tree(_block_cells(block))
                for block in predicted.get(page.page, [])
                if block.type is BlockType.TABLE
            ]
            for index, score in enumerate(_match_tables(reference, found), start=1):
                scores.append(score)
                breakdown.append(
                    TedsBreakdownItem(
                        fixture_id=truth.fixture_id,
                        page=page.page,
                        table_index=index,
                        value=score,
                    )
                )
    if not scores:
        return TedsMetric(status="not_applicable")
    return TedsMetric(
        status="measured", value=fmean(scores), table_count=len(scores), breakdown=breakdown
    )


def compile_offline_metric(
    tex_paths: Sequence[Path | None],
    *,
    verify: Callable[..., VerifyResult] = verify_tex,
) -> CompileMetric:
    """Compile every ``.tex`` in place; ``None`` marks a failed conversion."""

    total = len(tex_paths)
    if find_tectonic() is None:
        return CompileMetric(status="not_run", total=total, not_run_reason="tectonic_missing")
    if not tex_cache_status().templates_ready:
        return CompileMetric(
            status="not_run",
            total=total,
            tectonic_available=True,
            not_run_reason="tectonic_cache_missing",
        )
    if not total:
        return CompileMetric(
            status="not_run", tectonic_available=True, not_run_reason="no_documents"
        )

    compiled = 0
    for tex_path in tex_paths:
        if tex_path is None:
            continue
        try:
            result = verify(tex_path, offline=True)
        except VerificationError:
            continue
        compiled += result.ok and result.pdf_path is not None
    return CompileMetric(
        status="measured",
        percent=100.0 * compiled / total,
        compiled=compiled,
        total=total,
        tectonic_available=True,
    )


def speed_metric(
    convert: Callable[[str], object],
    pages: Mapping[str, int],
    *,
    repetitions: int = 3,
    warmup_runs: int = 1,
    clock: Callable[[], float] = time.perf_counter,
) -> SpeedMetric:
    """Time ``convert(fixture_id)`` for every fixture in ``pages`` (id -> page count)."""

    if repetitions < 1 or warmup_runs < 0:
        raise ValueError("repetitions debe ser >= 1 y warmup_runs >= 0")
    if any(count < 1 for count in pages.values()):
        raise ValueError("cada fixture debe tener al menos una página")
    if not pages:
        return SpeedMetric(status="not_run", not_run_reason="no_documents")

    samples: list[float] = []
    for run in range(warmup_runs + repetitions):
        per_page: list[float] = []
        for fixture_id, count in pages.items():
            started = clock()
            convert(fixture_id)
            per_page.append((clock() - started) / count)
        if run >= warmup_runs:
            samples.append(median(per_page))
    return SpeedMetric(
        status="measured",
        median=median(samples),
        min=min(samples),
        max=max(samples),
        samples=samples,
        pages=sum(pages.values()),
        warmup_runs=warmup_runs,
    )


__all__ = [
    "METRIC_VERSIONS",
    "CerBreakdownItem",
    "CerMetric",
    "CompileMetric",
    "Node",
    "SpeedMetric",
    "TedsBreakdownItem",
    "TedsMetric",
    "cer_metric",
    "compile_offline_metric",
    "edit_distance",
    "normalize_text",
    "speed_metric",
    "teds_struct",
    "teds_struct_metric",
    "tree_edit_distance",
]
