"""Canonical document model.

Coordinates are PDF points (1/72 inch) with the origin at the **top-left** of
the page, which matches the reading direction and the output of most OCR
toolkits. ``y`` grows downwards.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class DocType(StrEnum):
    """Coarse document family, used to pick engine presets."""

    ACADEMIC = "academic"
    BUSINESS = "business"
    UNKNOWN = "unknown"


class BlockType(StrEnum):
    TITLE = "title"
    SECTION = "section"
    PARAGRAPH = "paragraph"
    LIST_ITEM = "list_item"
    TABLE = "table"
    FIGURE = "figure"
    FORMULA = "formula"
    CAPTION = "caption"
    FOOTNOTE = "footnote"
    HEADER = "header"
    FOOTER = "footer"
    PAGE_NUMBER = "page_number"
    UNKNOWN = "unknown"


class BlockSource(StrEnum):
    DIGITAL = "digital"
    OCR = "ocr"
    VLM = "vlm"
    FORMULA_MODEL = "formula_model"
    TABLE_MODEL = "table_model"


class BBox(BaseModel):
    """Axis-aligned bounding box in page points (top-left origin)."""

    model_config = ConfigDict(frozen=True)

    x0: float
    y0: float
    x1: float
    y1: float

    @field_validator("x1")
    @classmethod
    def _x1_after_x0(cls, value: float, info: object) -> float:
        data = getattr(info, "data", {})
        x0 = data.get("x0")
        if x0 is not None and value < x0:
            raise ValueError("x1 must be >= x0")
        return value

    @field_validator("y1")
    @classmethod
    def _y1_after_y0(cls, value: float, info: object) -> float:
        data = getattr(info, "data", {})
        y0 = data.get("y0")
        if y0 is not None and value < y0:
            raise ValueError("y1 must be >= y0")
        return value

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    @property
    def area(self) -> float:
        return self.width * self.height

    def union(self, other: BBox) -> BBox:
        return BBox(
            x0=min(self.x0, other.x0),
            y0=min(self.y0, other.y0),
            x1=max(self.x1, other.x1),
            y1=max(self.y1, other.y1),
        )


class TextStyle(BaseModel):
    font_name: str | None = None
    font_size: float | None = None
    bold: bool = False
    italic: bool = False
    monospace: bool = False
    alignment: str | None = None


class Block(BaseModel):
    """A single semantic unit on a page."""

    id: str
    type: BlockType
    text: str = ""
    bbox: BBox | None = None
    style: TextStyle = Field(default_factory=TextStyle)
    level: int | None = None
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    reading_order: int = 0
    source: BlockSource = BlockSource.DIGITAL
    #: Engine-specific payload (e.g. table HTML, picture availability).
    data: dict[str, Any] = Field(default_factory=dict)


class Page(BaseModel):
    index: int
    width: float
    height: float
    blocks: list[Block] = Field(default_factory=list)
    rotation: int = 0

    @property
    def text(self) -> str:
        return "\n".join(block.text for block in self.blocks if block.text)


class DocumentMetadata(BaseModel):
    title: str | None = None
    author: str | None = None
    subject: str | None = None
    keywords: str | None = None
    creator: str | None = None
    producer: str | None = None
    language: str = "english"
    created: str | None = None


class Document(BaseModel):
    metadata: DocumentMetadata = Field(default_factory=DocumentMetadata)
    pages: list[Page] = Field(default_factory=list)
    source_path: str | None = None
    doc_type: DocType = DocType.UNKNOWN
    is_digital: bool = False
    #: Engine that produced this document ("digital", "ocr", "docling").
    engine: str = "digital"

    @property
    def text(self) -> str:
        return "\n".join(page.text for page in self.pages)

    @property
    def page_count(self) -> int:
        return len(self.pages)

    @property
    def block_count(self) -> int:
        return sum(len(page.blocks) for page in self.pages)

    @property
    def char_count(self) -> int:
        return sum(len(block.text) for page in self.pages for block in page.blocks)
