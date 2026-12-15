from __future__ import annotations

from pathlib import Path

import pytest

from latexscanner.engines import formula as formula_module
from latexscanner.engines.formula import enrich_document_formulas, formula_models_ready
from latexscanner.ingest import extract
from latexscanner.ir.schema import BlockSource, BlockType


def test_enrich_formulas_uses_crop_and_provider(
    rich_pdf: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LATEXSCANNER_MODELS_DIR", str(tmp_path / "empty-models"))
    document = extract(rich_pdf)
    formula = next(
        block for page in document.pages for block in page.blocks if block.type is BlockType.FORMULA
    )
    assert "latex" not in formula.data

    seen: dict[str, tuple[int, int]] = {}

    def fake_recognize(image: object) -> str:
        size = image.size  # type: ignore[attr-defined]
        seen["size"] = (int(size[0]), int(size[1]))
        return r"E = mc^2"

    monkeypatch.setattr(formula_module, "formula_models_ready", lambda: True)
    monkeypatch.setattr(formula_module, "recognize_formula", fake_recognize)

    assert enrich_document_formulas(document) == 1
    assert formula.data["latex"] == r"E = mc^2"
    assert formula.source is BlockSource.FORMULA_MODEL
    assert seen["size"][0] > 0 and seen["size"][1] > 0


def test_enrich_formulas_is_inert_without_model(
    rich_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LATEXSCANNER_MODELS_DIR", str(tmp_path / "empty-models"))
    document = extract(rich_pdf)
    assert enrich_document_formulas(document) == 0
    formula = next(
        block for page in document.pages for block in page.blocks if block.type is BlockType.FORMULA
    )
    assert "latex" not in formula.data


def test_formula_model_catalog_and_optional_smoke(
    rich_pdf: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("pix2tex")
    monkeypatch.delenv("LATEXSCANNER_MODELS_DIR", raising=False)
    if not formula_models_ready():
        pytest.skip("formula model weights not downloaded")
    document = extract(rich_pdf)
    formula = next(
        block for page in document.pages for block in page.blocks if block.type is BlockType.FORMULA
    )
    assert formula.data.get("latex")
    assert formula.source is BlockSource.FORMULA_MODEL
