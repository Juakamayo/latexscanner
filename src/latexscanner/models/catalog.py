"""Local model catalog.

Models are never bundled with the installer: each entry documents its license,
tier and approximate size. ``bundled=True`` means the models ship inside the
Python package itself (RapidOCR wheels include their ONNX files).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelSpec:
    id: str
    display_name: str
    tier: str
    license: str
    approx_size_bytes: int
    description: str = ""
    bundled: bool = False


CATALOG: tuple[ModelSpec, ...] = (
    ModelSpec(
        id="rapidocr",
        display_name="RapidOCR (PP-OCRv6 small, ONNX Runtime)",
        tier="cpu",
        license="Apache-2.0",
        approx_size_bytes=40_000_000,
        bundled=True,
        description="OCR ligero incluido en el paquete pip; no requiere descarga.",
    ),
    ModelSpec(
        id="docling",
        display_name="Docling: layout (Heron) + TableFormer + RapidOCR",
        tier="cpu",
        license="MIT (Docling); modelos en Hugging Face (ver docs/architecture.md)",
        approx_size_bytes=730_000_000,
        description="Layout, estructura de tablas y OCR para el motor Docling.",
    ),
    ModelSpec(
        id="formula",
        display_name="pix2tex / LaTeX-OCR (reconocimiento de fórmulas)",
        tier="cpu",
        license="MIT (pix2tex / LaTeX-OCR); pesos en GitHub Releases",
        approx_size_bytes=121_600_000,
        description="Convierte recortes de fórmulas en LaTeX; requiere el extra 'formula'.",
    ),
)


def get_spec(model_id: str) -> ModelSpec | None:
    for spec in CATALOG:
        if spec.id == model_id:
            return spec
    return None


__all__ = ["CATALOG", "ModelSpec", "get_spec"]
