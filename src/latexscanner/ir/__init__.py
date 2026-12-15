"""Intermediate representation (IR) shared by every engine and emitter.

The IR is intentionally engine-agnostic: Docling, Tesseract, a local VLM or the
digital-PDF extractor all normalise their output into these models. The LaTeX
emitter only ever reads the IR.
"""

from latexscanner.ir.schema import (
    BBox,
    Block,
    BlockType,
    DocType,
    Document,
    DocumentMetadata,
    Page,
    TextStyle,
)

__all__ = [
    "BBox",
    "Block",
    "BlockType",
    "DocType",
    "Document",
    "DocumentMetadata",
    "Page",
    "TextStyle",
]
