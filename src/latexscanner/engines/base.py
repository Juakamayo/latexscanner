"""Shared contracts for recognition engines (Docling, OCR, VLM...)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from latexscanner.ir.schema import Document


class Engine(ABC):
    """A recognition engine turns a file into the IR."""

    name: str = "base"
    #: Hardware tier required by this engine: "cpu" or "gpu".
    tier: str = "cpu"

    @abstractmethod
    def available(self) -> bool:
        """Whether the engine's dependencies/models are installed."""

    @abstractmethod
    def parse(self, path: Path) -> Document:
        """Parse ``path`` into the IR."""


class DigitalPdfEngine(Engine):
    """Built-in extractor for born-digital PDFs (no models required)."""

    name = "digital-pdf"
    tier = "cpu"

    def available(self) -> bool:
        return True

    def parse(self, path: Path) -> Document:
        from latexscanner.ingest.pdf import extract

        return extract(path)
