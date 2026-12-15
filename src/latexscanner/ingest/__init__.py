"""Input ingestion: classify the file and route it to the right extractor."""

from __future__ import annotations

from pathlib import Path

from latexscanner.ingest import pdf
from latexscanner.ir.schema import Document

SUPPORTED_SUFFIXES = {".pdf"}


def extract(path: Path) -> Document:
    """Extract any supported document into the IR.

    M0 only supports digital PDFs. Images and scanned PDFs are routed to OCR
    engines in M1.
    """

    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise pdf.UnsupportedDocumentError(
            f"Unsupported input '{suffix}'. M0 supports: {', '.join(sorted(SUPPORTED_SUFFIXES))}. "
            "Images and scans arrive with the OCR engine in M1."
        )
    return pdf.extract(path)


__all__ = ["SUPPORTED_SUFFIXES", "extract"]
