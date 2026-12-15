"""Input ingestion: classify the file and route it to the right engine."""

from __future__ import annotations

from pathlib import Path

from latexscanner.ir.schema import Document
from latexscanner.preprocess.render import (
    IMAGE_SUFFIXES,
    PDF_SUFFIXES,
    SUPPORTED_SUFFIXES,
)


def extract(
    path: Path,
    *,
    engine: str = "auto",
    dpi: int = 200,
    assets_dir: Path | None = None,
) -> Document:
    """Extract any supported document into the IR.

    Thin wrapper around :func:`latexscanner.engines.router.parse` kept as the
    stable ingestion entry point used by the CLI and tests.
    """

    from latexscanner.engines.router import parse

    return parse(path, engine=engine, dpi=dpi, assets_dir=assets_dir)


__all__ = ["IMAGE_SUFFIXES", "PDF_SUFFIXES", "SUPPORTED_SUFFIXES", "extract"]
