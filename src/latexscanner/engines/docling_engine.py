"""Docling engine (CPU): layout analysis, reading order, tables and OCR.

Docling models are never downloaded implicitly. They live in
``<models_dir>/docling`` and are fetched explicitly with
``latexscanner models download docling``. The engine forces the Hugging Face
libraries into offline mode so a conversion can never reach the network.
"""

from __future__ import annotations

import importlib.util
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from latexscanner.config import models_dir
from latexscanner.engines.base import Engine
from latexscanner.errors import (
    DocumentParseError,
    EngineNotAvailableError,
    ModelNotAvailableError,
    ProcessingCancelledError,
    UnsupportedDocumentError,
)
from latexscanner.ingest.classify import detect_doc_type, detect_language
from latexscanner.ir.schema import (
    BBox,
    Block,
    BlockSource,
    BlockType,
    Document,
    DocumentMetadata,
    Page,
    TextStyle,
)
from latexscanner.preprocess.render import SUPPORTED_SUFFIXES, pdf_page_count
from latexscanner.progress import RunContext

DOCLING_BUNDLE = "docling"

_LABEL_MAP: dict[str, BlockType] = {
    "title": BlockType.TITLE,
    "section_header": BlockType.SECTION,
    "text": BlockType.PARAGRAPH,
    "paragraph": BlockType.PARAGRAPH,
    "list_item": BlockType.LIST_ITEM,
    "checkbox_selected": BlockType.LIST_ITEM,
    "checkbox_unselected": BlockType.LIST_ITEM,
    "table": BlockType.TABLE,
    "picture": BlockType.FIGURE,
    "chart": BlockType.FIGURE,
    "caption": BlockType.CAPTION,
    "footnote": BlockType.FOOTNOTE,
    "page_header": BlockType.HEADER,
    "page_footer": BlockType.FOOTER,
    "formula": BlockType.FORMULA,
    "code": BlockType.PARAGRAPH,
    "reference": BlockType.PARAGRAPH,
    "handwritten_text": BlockType.PARAGRAPH,
}

_OCR_PARAMS = {"Global.log_level": "error"}


def docling_models_path() -> Path:
    return models_dir() / DOCLING_BUNDLE


def docling_models_ready() -> bool:
    root = docling_models_path()
    return root.is_dir() and any(path.is_file() for path in root.rglob("*"))


@lru_cache(maxsize=2)
def _get_converter(artifacts: str) -> Any:
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions, RapidOcrOptions
    from docling.document_converter import (
        DocumentConverter,
        ImageFormatOption,
        PdfFormatOption,
    )

    options = PdfPipelineOptions(
        artifacts_path=Path(artifacts),
        do_ocr=True,
        do_table_structure=True,
        generate_picture_images=True,
        generate_page_images=False,
        do_code_enrichment=False,
        do_formula_enrichment=False,
        do_picture_classification=False,
        do_picture_description=False,
        enable_remote_services=False,
    )
    options.ocr_options = RapidOcrOptions(rapidocr_params=dict(_OCR_PARAMS))
    return DocumentConverter(
        format_options={
            InputFormat.PDF: PdfFormatOption(pipeline_options=options),
            InputFormat.IMAGE: ImageFormatOption(pipeline_options=options),
        }
    )


def _force_offline() -> None:
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    os.environ.setdefault("DO_NOT_TRACK", "1")


def _to_bbox(bbox: Any, page_height: float) -> BBox:
    """Convert a Docling bbox (bottom-left origin) to our top-left origin."""

    origin = str(getattr(bbox, "coord_origin", "BOTTOMLEFT")).upper()
    left, top, right, bottom = (
        float(bbox.l),
        float(bbox.t),
        float(bbox.r),
        float(bbox.b),
    )
    if "TOPLEFT" in origin:
        y0, y1 = top, bottom
    else:
        y0, y1 = page_height - top, page_height - bottom
    x0, x1 = sorted((left, right))
    y0, y1 = sorted((y0, y1))
    return BBox(x0=round(x0, 2), y0=round(y0, 2), x1=round(x1, 2), y1=round(y1, 2))


def _label_value(item: Any) -> str:
    label = getattr(item, "label", "")
    value = getattr(label, "value", label)
    return str(value).rsplit(".", 1)[-1].lower()


class DoclingEngine(Engine):
    name = "docling"
    tier = "cpu"

    def available(self) -> bool:
        return importlib.util.find_spec("docling") is not None

    def models_ready(self) -> bool:
        return docling_models_ready()

    def parse(
        self,
        path: Path,
        *,
        dpi: int = 200,
        assets_dir: Path | None = None,
        context: RunContext | None = None,
    ) -> Document:
        del dpi
        if not self.available():
            raise EngineNotAvailableError(
                "El motor Docling no está instalado. Instálalo con: uv sync --extra cpu"
            )
        if not docling_models_ready():
            raise ModelNotAvailableError(
                "Faltan los modelos locales de Docling. Descárgalos una vez con: "
                "latexscanner models download docling"
            )
        if path.suffix.lower() not in SUPPORTED_SUFFIXES:
            raise UnsupportedDocumentError(f"Formato no soportado: '{path.suffix}'.")

        _force_offline()
        converter = _get_converter(str(docling_models_path()))

        def on_progress(progress: Any) -> None:
            if context is None:
                return
            context.check_cancelled()
            kind = getattr(progress, "kind", None)
            kind_value = str(getattr(kind, "value", kind))
            if kind_value == "page_completed":
                done = int(getattr(progress, "completed_pages", 0) or 0)
                total = int(getattr(progress, "total_pages", 0) or 0)
                if total:
                    context.total_pages = total
                context.report(
                    "extract",
                    done,
                    total or context.total_pages,
                    f"Página {done} de {total or context.total_pages}",
                )

        if context is not None:
            context.check_cancelled()
            context.report("classify", 0, 0, "Analizando diseño con Docling…")
            try:
                context.total_pages = pdf_page_count(path) if path.suffix.lower() == ".pdf" else 1
            except Exception:
                context.total_pages = 0
        try:
            result = converter.convert(str(path), progress_callback=on_progress)
        except ProcessingCancelledError:
            raise
        except Exception as exc:  # Docling wraps many backend errors
            raise DocumentParseError(f"Docling no pudo procesar '{path.name}': {exc}") from exc
        if context is not None:
            context.check_cancelled()

        source = result.document
        pages: dict[int, Page] = {}
        for page_no, page_item in source.pages.items():
            size = page_item.size
            pages[int(page_no)] = Page(
                index=int(page_no) - 1,
                width=float(size.width),
                height=float(size.height),
            )

        counters: dict[int, int] = {}
        order = 0
        for item, _nesting in source.iterate_items():
            prov = getattr(item, "prov", None)
            if not prov:
                continue
            page_no = int(prov[0].page_no)
            page = pages.get(page_no)
            if page is None:
                continue

            block_type = _LABEL_MAP.get(_label_value(item), BlockType.UNKNOWN)
            text = str(getattr(item, "text", "") or "").strip()
            data: dict[str, Any] = {}

            if block_type is BlockType.TABLE:
                try:
                    text = item.export_to_markdown(doc=source).strip()
                except Exception:
                    text = ""
                try:
                    data["html"] = item.export_to_html(doc=source)
                except Exception:
                    data["has_table"] = True
                grid = getattr(getattr(item, "data", None), "grid", None)
                if grid:
                    rows = [
                        [str(getattr(cell, "text", "") or "").strip() for cell in row]
                        for row in grid
                    ]
                    if any(any(cell for cell in row) for row in rows):
                        data["rows"] = rows
            elif block_type is BlockType.FIGURE and assets_dir is not None:
                try:
                    image = item.get_image(source)
                except Exception:
                    image = None
                if image is not None:
                    assets_dir.mkdir(parents=True, exist_ok=True)
                    name = f"figure-p{page_no}-{counters.get(page_no, 0) + 1}.png"
                    image.save(assets_dir / name)
                    data["image"] = name

            if not text and block_type is not BlockType.FIGURE:
                continue

            counters[page_no] = counters.get(page_no, 0) + 1
            level: int | None = None
            if block_type is BlockType.SECTION:
                level = max(1, min(int(getattr(item, "level", 1) or 1), 3))
            elif block_type is BlockType.TITLE:
                level = 1

            page.blocks.append(
                Block(
                    id=f"p{page_no}-b{counters[page_no]}",
                    type=block_type,
                    text=text,
                    bbox=_to_bbox(prov[0].bbox, page.height),
                    style=TextStyle(),
                    level=level,
                    confidence=1.0,
                    reading_order=order,
                    source=BlockSource.OCR,
                    data=data,
                )
            )
            order += 1

        document = Document(
            pages=[pages[key] for key in sorted(pages)],
            source_path=str(path),
            is_digital=False,
            engine=self.name,
            metadata=DocumentMetadata(
                title=next(
                    (
                        block.text
                        for page in pages.values()
                        for block in page.blocks
                        if block.type is BlockType.TITLE
                    ),
                    None,
                )
            ),
        )
        document.metadata.language = detect_language(document.text)
        document.doc_type = detect_doc_type(document.text)

        if document.block_count == 0:
            raise DocumentParseError("Docling no detectó contenido en el documento.")
        if context is not None and document.pages:
            context.total_pages = len(document.pages)
            context.report(
                "extract",
                len(document.pages),
                len(document.pages),
                f"Página {len(document.pages)} de {len(document.pages)}",
            )
        return document


__all__ = ["DOCLING_BUNDLE", "DoclingEngine", "docling_models_path", "docling_models_ready"]
