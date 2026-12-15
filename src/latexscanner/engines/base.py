"""Shared contract for recognition engines."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from latexscanner.ir.schema import Document
from latexscanner.progress import RunContext


class Engine(ABC):
    """A recognition engine turns a document into the IR."""

    name: str = "base"
    #: Hardware tier required by this engine: "cpu" or "gpu".
    tier: str = "cpu"

    @abstractmethod
    def available(self) -> bool:
        """Whether the engine's Python dependencies are installed."""

    @abstractmethod
    def parse(
        self,
        path: Path,
        *,
        dpi: int = 200,
        assets_dir: Path | None = None,
        context: RunContext | None = None,
    ) -> Document:
        """Parse ``path`` into the IR.

        ``dpi`` controls PDF rasterisation for engines that work on images.
        ``assets_dir``, when given, lets engines dump cropped media (figures).
        ``context`` reports page progress, supports cancellation and carries
        completed pages to resume interrupted extractions.
        """
