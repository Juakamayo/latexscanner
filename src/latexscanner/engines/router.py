"""Engine selection: route each input to the best available engine."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path

from latexscanner.engines.base import Engine
from latexscanner.engines.digital import DigitalPdfEngine
from latexscanner.engines.docling_engine import DoclingEngine, docling_models_ready
from latexscanner.engines.formula import enrich_document_formulas
from latexscanner.engines.ocr import OcrEngine
from latexscanner.errors import (
    EngineNotAvailableError,
    LaTeXScannerError,
    UnsupportedDocumentError,
)
from latexscanner.ingest import pdf as digital_pdf
from latexscanner.ingest.classify import is_digital
from latexscanner.ir.schema import Document
from latexscanner.preprocess.render import (
    IMAGE_SUFFIXES,
    PDF_SUFFIXES,
    SUPPORTED_SUFFIXES,
)
from latexscanner.progress import RunContext


class EngineName(StrEnum):
    AUTO = "auto"
    DIGITAL = "digital"
    OCR = "ocr"
    DOCLING = "docling"


def _installed() -> dict[EngineName, Engine]:
    return {
        EngineName.DIGITAL: DigitalPdfEngine(),
        EngineName.OCR: OcrEngine(),
        EngineName.DOCLING: DoclingEngine(),
    }


def available_engines() -> list[str]:
    return [name.value for name, engine in _installed().items() if engine.available()]


def choose_engine(path: Path, requested: str = "auto") -> EngineName:
    """Decide which engine handles ``path``.

    ``auto`` rules:
    - PDFs whose *every* page has a real text layer -> exact digital extractor.
    - Scanned/mixed PDFs and images -> Docling when installed with local
      models, otherwise the lightweight RapidOCR engine.
    """

    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        supported = ", ".join(sorted(SUPPORTED_SUFFIXES))
        raise UnsupportedDocumentError(
            f"Formato no soportado: '{suffix or path.name}'. Soportados: {supported}."
        )

    engines = _installed()
    try:
        choice = EngineName(requested.lower())
    except ValueError as exc:
        valid = ", ".join(name.value for name in EngineName)
        raise UnsupportedDocumentError(
            f"Motor desconocido: '{requested}'. Opciones: {valid}."
        ) from exc

    if choice is not EngineName.AUTO:
        if suffix in IMAGE_SUFFIXES and choice is EngineName.DIGITAL:
            raise UnsupportedDocumentError(
                "El motor 'digital' solo trabaja con PDFs; usa 'ocr' o 'docling' para imágenes."
            )
        engine = engines[choice]
        if not engine.available():
            raise EngineNotAvailableError(_install_hint(choice))
        if choice is EngineName.DOCLING and not docling_models_ready():
            raise EngineNotAvailableError(
                "Faltan los modelos locales de Docling. Descárgalos una vez con: "
                "latexscanner models download docling"
            )
        return choice

    if suffix in PDF_SUFFIXES:
        try:
            chars = digital_pdf.probe(path)
        except Exception as exc:
            raise UnsupportedDocumentError(f"No se pudo abrir el PDF '{path.name}': {exc}") from exc
        if is_digital(chars):
            return EngineName.DIGITAL

    if engines[EngineName.DOCLING].available() and docling_models_ready():
        return EngineName.DOCLING
    if engines[EngineName.OCR].available():
        return EngineName.OCR

    raise EngineNotAvailableError(
        "No hay ningún motor instalado para documentos escaneados o imágenes. "
        "Instala el OCR ligero con 'uv sync --extra ocr' o Docling con "
        "'uv sync --extra cpu' y 'latexscanner models download docling'."
    )


def _install_hint(name: EngineName) -> str:
    if name is EngineName.OCR:
        return "El motor OCR no está instalado. Instálalo con: uv sync --extra ocr"
    if name is EngineName.DOCLING:
        return "El motor Docling no está instalado. Instálalo con: uv sync --extra cpu"
    return f"El motor '{name.value}' no está disponible."


def parse(
    path: Path,
    *,
    engine: str = "auto",
    dpi: int = 200,
    assets_dir: Path | None = None,
    context: RunContext | None = None,
) -> Document:
    """Parse ``path`` into the IR using the chosen (or automatic) engine."""

    if not path.exists():
        raise UnsupportedDocumentError(f"No existe el archivo: {path}")
    if dpi < 72 or dpi > 600:
        raise UnsupportedDocumentError("El DPI debe estar entre 72 y 600.")

    if context is not None:
        context.report("classify", 0, 0, "Seleccionando motor de extracción…")
    name = choose_engine(path, engine)
    if context is not None:
        context.report("classify", 0, 0, f"Motor seleccionado: {name.value}")
    selected = _installed()[name]
    try:
        document = selected.parse(path, dpi=dpi, assets_dir=assets_dir, context=context)
    except LaTeXScannerError:
        raise
    document.engine = name.value
    if context is not None:
        context.report(
            "extract",
            len(document.pages),
            len(document.pages),
            f"Documento extraído con {name.value}",
        )
    enrich_document_formulas(document, dpi=dpi, context=context)
    return document


__all__ = ["EngineName", "available_engines", "choose_engine", "parse"]
