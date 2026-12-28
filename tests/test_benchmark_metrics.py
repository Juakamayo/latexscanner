from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import pytest

from latexscanner.benchmark import metrics
from latexscanner.benchmark.fixtures import GroundTruth
from latexscanner.benchmark.metrics import (
    Node,
    cer_metric,
    compile_offline_metric,
    edit_distance,
    speed_metric,
    teds_struct,
    teds_struct_metric,
    tree_edit_distance,
)
from latexscanner.errors import VerificationError
from latexscanner.ir.schema import Block, BlockType, Document, Page
from latexscanner.verify import CACHE_WARM_VERSION, TexCacheStatus, VerifyResult

GRID = "<table><tr><td>A</td><td>B</td></tr><tr><td>1</td><td>2</td></tr></table>"
ROW = "<table><tr><td>A</td><td>B</td></tr></table>"


def _truth(*pages: list[dict[str, Any]], fixture_id: str = "doc") -> GroundTruth:
    return GroundTruth.model_validate(
        {
            "fixture_id": fixture_id,
            "schema_version": "1.0",
            "pages": [{"page": n, "blocks": blocks} for n, blocks in enumerate(pages, start=1)],
        }
    )


def _document(*pages: list[Block]) -> Document:
    return Document(
        pages=[Page(index=i, width=595, height=842, blocks=b) for i, b in enumerate(pages)]
    )


def _block(text: str = "", kind: BlockType = BlockType.PARAGRAPH, **data: Any) -> Block:
    return Block(id="b", type=kind, text=text, data=data)


def _table(html: str) -> Block:
    return _block("ignored", BlockType.TABLE, html=html)


# ------------------------------------------------------------------------- CER


def _reference_distance(left: str, right: str) -> int:
    previous = list(range(len(right) + 1))
    for i, a in enumerate(left, start=1):
        current = [i]
        for j, b in enumerate(right, start=1):
            current.append(min(previous[j] + 1, current[-1] + 1, previous[j - 1] + (a != b)))
        previous = current
    return previous[-1]


def test_edit_distance_matches_the_textbook_algorithm() -> None:
    assert edit_distance("kitten", "sitting") == 3
    assert edit_distance("", "abc") == edit_distance("abc", "") == 3
    rng = random.Random(7)
    for _ in range(400):
        left = "".join(rng.choices("abñ ", k=rng.randrange(0, 90)))
        right = "".join(rng.choices("abñ ", k=rng.randrange(0, 90)))
        assert edit_distance(left, right) == _reference_distance(left, right)


def test_cer_normalises_unicode_and_whitespace_but_not_case() -> None:
    truth = _truth([{"type": "paragraph", "text": "Año  nuevo"}])
    assert cer_metric([(truth, _document([_block("An\u0303o\nnuevo ")]))]).value == 0.0
    assert cer_metric([(truth, _document([_block("año nuevo")]))]).value == pytest.approx(1 / 9)


def test_cer_is_a_micro_average_that_excludes_page_furniture() -> None:
    long = _truth([{"type": "paragraph", "text": "a" * 90}], fixture_id="long")
    short = _truth([{"type": "paragraph", "text": "b" * 10}], fixture_id="short")
    furniture = [
        _block("Cabecera", BlockType.HEADER),
        _block("7", BlockType.PAGE_NUMBER),
        _block("Pie", BlockType.FOOTER),
    ]
    result = cer_metric(
        [(long, _document([_block("a" * 90), *furniture])), (short, _document([_block("c" * 10)]))]
    )
    assert result.value == pytest.approx(0.1)  # the macro average would be 0.5
    assert [item.edits for item in result.breakdown] == [0, 10]


def test_cer_penalises_missing_and_unexpected_pages_and_failed_documents() -> None:
    truth = _truth([{"type": "paragraph", "text": "abcd"}], [{"type": "paragraph", "text": "efgh"}])
    assert cer_metric([(truth, _document([_block("abcd")]))]).value == 0.5
    assert cer_metric([(truth, None)]).value == 1.0

    extra = cer_metric([(truth, _document([_block("abcd")], [_block("efgh")], [_block("spam")]))])
    assert extra.value == 0.5
    assert extra.breakdown[-1].cer is None


def test_cer_reads_table_cells_instead_of_markdown() -> None:
    truth = _truth([{"type": "table", "html": GRID}])
    table = _block("| A | B |\n|---|---|\n| 1 | 2 |", BlockType.TABLE, html=GRID)
    assert cer_metric([(truth, _document([table]))]).value == 0.0


# ------------------------------------------------------------------------ TEDS


def test_tree_edit_distance_known_cases() -> None:
    def node(name: str, *children: Node) -> Node:
        return Node((name, 1, 1), children)

    # Example from Zhang & Shasha (1989): distance 2.
    left = node("f", node("d", node("a"), node("c", node("b"))), node("e"))
    right = node("f", node("c", node("d", node("a"), node("b"))), node("e"))
    assert tree_edit_distance(left, right) == tree_edit_distance(right, left) == 2
    assert tree_edit_distance(left, left) == 0
    assert tree_edit_distance(node("a"), node("b")) == 1


def test_teds_struct_known_cases() -> None:
    assert teds_struct(GRID, GRID) == 1.0
    # 7 nodes against 4: the missing row costs its three nodes.
    assert teds_struct(GRID, ROW) == teds_struct(ROW, GRID) == pytest.approx(1 - 3 / 7)
    merged = '<table><tr><td colspan="2">A</td></tr><tr><td>1</td><td>2</td></tr></table>'
    # Delete one cell and change the span of the other.
    assert teds_struct(GRID, merged) == pytest.approx(1 - 2 / 7)


def test_teds_struct_ignores_text_sections_and_header_cells() -> None:
    other = (
        "<table><thead><tr><th>x<th>y</thead>"
        "<tbody><tr><td>&lt;p&gt;<td><b>z</b></tbody></table><table><tr><td>2</td></tr></table>"
    )
    assert teds_struct(GRID, other) == 1.0


def test_teds_metric_scores_missed_tables_as_zero() -> None:
    truth = _truth([{"type": "table", "html": GRID}, {"type": "table", "rows": [["A", "B"]]}])
    result = teds_struct_metric([(truth, _document([_table(ROW)]))])
    assert [item.value for item in result.breakdown] == [0.0, 1.0]
    assert (result.value, result.table_count) == (0.5, 2)
    assert teds_struct_metric([(truth, None)]).value == 0.0


def test_teds_metric_is_not_shifted_by_a_spurious_table() -> None:
    truth = _truth([{"type": "table", "html": GRID}])
    assert teds_struct_metric([(truth, _document([_table(ROW), _table(GRID)]))]).value == 1.0


def test_teds_metric_without_tables_is_not_applicable() -> None:
    truth = _truth([{"type": "paragraph", "text": "a"}])
    result = teds_struct_metric([(truth, _document([_table(GRID)]))])
    assert (result.status, result.value) == ("not_applicable", None)


# --------------------------------------------------------------------- compile


def _fake_toolchain(monkeypatch: pytest.MonkeyPatch, *, tectonic: bool, warm: bool) -> None:
    status = TexCacheStatus(Path("cache"), warm, 0, 0, None, None)
    if warm:
        status.warm_version = CACHE_WARM_VERSION
    monkeypatch.setattr(metrics, "find_tectonic", lambda: "tectonic" if tectonic else None)
    monkeypatch.setattr(metrics, "tex_cache_status", lambda: status)


@pytest.mark.parametrize(
    ("tectonic", "reason"), [(False, "tectonic_missing"), (True, "tectonic_cache_missing")]
)
def test_compile_metric_is_not_run_without_toolchain(
    monkeypatch: pytest.MonkeyPatch, tectonic: bool, reason: str
) -> None:
    _fake_toolchain(monkeypatch, tectonic=tectonic, warm=False)
    result = compile_offline_metric([Path("a.tex")])
    assert (result.status, result.percent, result.not_run_reason) == ("not_run", None, reason)


def test_compile_metric_counts_every_kind_of_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_toolchain(monkeypatch, tectonic=True, warm=True)

    def verify(path: Path, *, offline: bool) -> VerifyResult:
        assert offline
        if path.name == "timeout.tex":
            raise VerificationError("timeout")
        pdf = path.with_suffix(".pdf") if path.name == "ok.tex" else None
        return VerifyResult(ok=path.name != "bad.tex", tex_path=path, pdf_path=pdf)

    paths = [Path(f"{name}.tex") for name in ("ok", "bad", "timeout", "no-pdf")]
    result = compile_offline_metric([*paths, None], verify=verify)
    assert (result.compiled, result.total, result.percent) == (1, 5, 20.0)


# ----------------------------------------------------------------------- speed


def test_speed_metric_discards_warmup_and_reports_dispersion() -> None:
    now = 0.0
    # Seconds per call: warm-up, then two repetitions over fixtures "a" and "b".
    durations = iter([100.0, 100.0, 2.0, 8.0, 4.0, 12.0])

    def convert(fixture_id: str) -> None:
        nonlocal now
        now += next(durations)

    result = speed_metric(convert, {"a": 1, "b": 2}, repetitions=2, clock=lambda: now)
    assert result.samples == [3.0, 5.0]
    assert (result.median, result.min, result.max) == (4.0, 3.0, 5.0)
    assert (result.pages, result.warmup_runs) == (3, 1)


def test_speed_metric_rejects_invalid_configuration() -> None:
    with pytest.raises(ValueError):
        speed_metric(lambda _: None, {"a": 1}, repetitions=0)
    with pytest.raises(ValueError):
        speed_metric(lambda _: None, {"a": 0})
    assert speed_metric(lambda _: None, {}).status == "not_run"
