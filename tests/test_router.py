from __future__ import annotations

from pathlib import Path

import pytest

from latexscanner.engines.router import EngineName, choose_engine
from latexscanner.errors import (
    EngineNotAvailableError,
    UnsupportedDocumentError,
)
from latexscanner.ingest import extract


def test_digital_pdf_uses_digital_engine(sample_pdf: Path) -> None:
    assert choose_engine(sample_pdf) is EngineName.DIGITAL
    assert extract(sample_pdf).engine == "digital"


def test_image_auto_never_uses_digital(
    text_image: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from latexscanner.engines import OcrEngine

    monkeypatch.setenv("LATEXSCANNER_MODELS_DIR", str(tmp_path / "empty-models"))
    monkeypatch.setattr(OcrEngine, "available", lambda self: True)
    assert choose_engine(text_image) is EngineName.OCR


def test_scanned_pdf_auto_never_uses_digital(
    scanned_pdf: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from latexscanner.engines import OcrEngine

    monkeypatch.setenv("LATEXSCANNER_MODELS_DIR", str(tmp_path / "empty-models"))
    monkeypatch.setattr(OcrEngine, "available", lambda self: True)
    assert choose_engine(scanned_pdf) is EngineName.OCR


def test_explicit_digital_on_scan_raises(scanned_pdf: Path) -> None:
    with pytest.raises(UnsupportedDocumentError):
        extract(scanned_pdf, engine="digital")


def test_digital_engine_rejects_images(text_image: Path) -> None:
    with pytest.raises(UnsupportedDocumentError, match="solo trabaja con PDFs"):
        choose_engine(text_image, "digital")


def test_docling_requires_local_models(
    text_image: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("LATEXSCANNER_MODELS_DIR", str(tmp_path / "empty-models"))
    with pytest.raises(EngineNotAvailableError, match="Docling"):
        choose_engine(text_image, "docling")


def test_unknown_engine_is_rejected(text_image: Path) -> None:
    with pytest.raises(UnsupportedDocumentError, match="Motor desconocido"):
        choose_engine(text_image, "nope")


def test_unsupported_suffix_is_rejected(tmp_path: Path) -> None:
    document = tmp_path / "documento.docx"
    document.write_bytes(b"not supported")
    with pytest.raises(UnsupportedDocumentError, match="Formato no soportado"):
        choose_engine(document)


def test_auto_without_any_engine_explains_what_to_install(
    text_image: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from latexscanner.engines import DoclingEngine, OcrEngine

    monkeypatch.setenv("LATEXSCANNER_MODELS_DIR", str(tmp_path / "empty-models"))
    monkeypatch.setattr(OcrEngine, "available", lambda self: False)
    monkeypatch.setattr(DoclingEngine, "available", lambda self: False)

    with pytest.raises(EngineNotAvailableError, match="ningún motor"):
        choose_engine(text_image)
