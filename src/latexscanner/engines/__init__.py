"""Recognition engines and routing."""

from latexscanner.engines.base import Engine
from latexscanner.engines.digital import DigitalPdfEngine
from latexscanner.engines.docling_engine import DoclingEngine
from latexscanner.engines.ocr import OcrEngine
from latexscanner.engines.router import EngineName, available_engines, choose_engine, parse

__all__ = [
    "DigitalPdfEngine",
    "DoclingEngine",
    "Engine",
    "EngineName",
    "OcrEngine",
    "available_engines",
    "choose_engine",
    "parse",
]
