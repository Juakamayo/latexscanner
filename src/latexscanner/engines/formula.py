"""Optional local formula recognition over page crops (pix2tex / LaTeX-OCR).

The model weights are never downloaded implicitly: they live in
``<models_dir>/formula`` and are fetched explicitly with
``latexscanner models download formula``. When pix2tex or the weights are not
installed this module is inert and formula blocks keep their text fallback.
"""

from __future__ import annotations

import importlib.util
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image

from latexscanner.config import models_dir
from latexscanner.ir.schema import BlockSource, BlockType, Document
from latexscanner.preprocess.render import render_pdf_crop
from latexscanner.progress import RunContext

FORMULA_BUNDLE = "formula"
FORMULA_FILES = ("weights.pth", "image_resizer.pth")


def formula_models_path() -> Path:
    return models_dir() / FORMULA_BUNDLE


def formula_models_ready() -> bool:
    root = formula_models_path()
    if importlib.util.find_spec("pix2tex") is None:
        return False
    return all((root / name).is_file() for name in FORMULA_FILES)


@lru_cache(maxsize=1)
def _get_model(models_root: str) -> Any:
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    os.environ.setdefault("NO_ALBUMENTATIONS_UPDATE", "1")
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    import pix2tex
    from munch import Munch
    from pix2tex.cli import LatexOCR

    package_root = Path(pix2tex.__file__).resolve().parent
    config = package_root / "model" / "settings" / "config.yaml"
    root = Path(models_root)
    arguments = Munch(
        {
            "config": str(config),
            "checkpoint": str(root / "weights.pth"),
            "no_cuda": True,
            "no_resize": False,
        }
    )
    return LatexOCR(arguments)


def recognize_formula(image: Image.Image) -> str:
    """Recognise a formula crop and return LaTeX (empty string on failure)."""

    model = _get_model(str(formula_models_path()))
    prediction = model(image.convert("RGB"))
    return str(prediction).strip()


def enrich_document_formulas(
    document: Document, *, dpi: int = 200, context: RunContext | None = None
) -> int:
    """Fill ``data['latex']`` for formula blocks by OCR over rendered crops.

    Returns the number of formulas recognised. Does nothing when the optional
    model is not installed.
    """

    if not formula_models_ready():
        return 0
    source = Path(document.source_path) if document.source_path else None
    if source is None or source.suffix.lower() != ".pdf" or not source.is_file():
        return 0

    recognised = 0
    total_pages = len(document.pages)
    for page in document.pages:
        if context is not None:
            context.check_cancelled()
            context.report(
                "formulas",
                page.index + 1,
                total_pages,
                f"Reconociendo fórmulas: página {page.index + 1} de {total_pages}",
            )
        for block in page.blocks:
            if block.type is not BlockType.FORMULA:
                continue
            if block.data.get("latex") or block.bbox is None:
                continue
            try:
                image = render_pdf_crop(source, page.index, block.bbox, dpi=dpi, padding=4.0)
                latex = recognize_formula(image)
            except Exception:
                continue
            if latex:
                block.data["latex"] = latex
                block.source = BlockSource.FORMULA_MODEL
                recognised += 1
    return recognised


__all__ = [
    "FORMULA_BUNDLE",
    "FORMULA_FILES",
    "enrich_document_formulas",
    "formula_models_path",
    "formula_models_ready",
    "recognize_formula",
]
