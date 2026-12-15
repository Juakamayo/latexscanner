from __future__ import annotations

import os
from pathlib import Path

import pytest

pytest.importorskip("docling")

from latexscanner.engines.docling_engine import DoclingEngine, docling_models_ready

pytestmark = pytest.mark.skipif(
    not docling_models_ready(),
    reason="Docling models not downloaded (latexscanner models download docling)",
)


@pytest.fixture(scope="module")
def engine() -> DoclingEngine:
    return DoclingEngine()


def test_parses_scanned_pdf_offline(engine: DoclingEngine, scanned_pdf: Path) -> None:
    document = engine.parse(scanned_pdf)
    assert document.engine == "docling"
    assert document.page_count == 1
    assert document.block_count >= 3
    assert "Núñez" in document.text
    assert document.metadata.language == "spanish"


def test_blocks_have_page_space_bboxes(engine: DoclingEngine, scanned_pdf: Path) -> None:
    document = engine.parse(scanned_pdf)
    for page in document.pages:
        assert page.blocks
        for block in page.blocks:
            assert block.bbox is not None
            assert 0 <= block.bbox.x0 < block.bbox.x1 <= page.width + 1
            assert 0 <= block.bbox.y0 < block.bbox.y1 <= page.height + 1


def test_reads_scan_content_and_lists(engine: DoclingEngine, scanned_pdf: Path) -> None:
    document = engine.parse(scanned_pdf)
    assert "parrafo de prueba" in document.text
    assert "Primer elemento de la lista" in document.text


def test_does_not_need_network(engine: DoclingEngine, scanned_pdf: Path) -> None:
    # The engine forces HF_HUB_OFFLINE / TRANSFORMERS_OFFLINE before importing.
    engine.parse(scanned_pdf)
    assert os.environ.get("HF_HUB_OFFLINE") == "1"
    assert os.environ.get("TRANSFORMERS_OFFLINE") == "1"
