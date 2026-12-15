"""Built-in extractor for born-digital PDFs (exact text layer, no models)."""

from __future__ import annotations

from pathlib import Path

from latexscanner.engines.base import Engine
from latexscanner.errors import UnsupportedDocumentError
from latexscanner.ingest.pdf import extract
from latexscanner.ir.schema import Document
from latexscanner.progress import RunContext


class DigitalPdfEngine(Engine):
    name = "digital"
    tier = "cpu"

    def available(self) -> bool:
        return True

    def parse(
        self,
        path: Path,
        *,
        dpi: int = 200,
        assets_dir: Path | None = None,
        context: RunContext | None = None,
    ) -> Document:
        del dpi, assets_dir
        if path.suffix.lower() != ".pdf":
            raise UnsupportedDocumentError("El motor 'digital' solo admite PDFs con capa de texto.")
        return extract(path, context=context)
