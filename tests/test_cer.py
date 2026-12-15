from __future__ import annotations

import re
from pathlib import Path

from latexscanner.ingest import extract

_WHITESPACE = re.compile(r"\s+")


def _normalize(text: str) -> str:
    return _WHITESPACE.sub(" ", text).strip()


def _edit_distance(left: str, right: str) -> int:
    if len(left) < len(right):
        left, right = right, left
    previous = list(range(len(right) + 1))
    for i, char_left in enumerate(left, start=1):
        current = [i]
        for j, char_right in enumerate(right, start=1):
            cost = 0 if char_left == char_right else 1
            current.append(
                min(
                    previous[j] + 1,
                    current[j - 1] + 1,
                    previous[j - 1] + cost,
                )
            )
        previous = current
    return previous[-1]


def _cer(reference: str, hypothesis: str) -> float:
    ref = _normalize(reference)
    hyp = _normalize(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    return _edit_distance(ref, hyp) / len(ref)


def test_digital_pdf_cer_below_two_percent(sample_pdf: Path) -> None:
    document = extract(sample_pdf)
    reference = (
        "Informe de Prueba "
        "Este es un parrafo de prueba para el escaner. "
        "Contiene varias lineas de texto normal "
        "que deben reconstruirse como un solo bloque. "
        "- Primer elemento de la lista "
        "- Segundo elemento de la lista "
        "Resultados "
        "Caracteres especiales: 50% & #1_2 {x} ~ ^ \\ fin."
    )
    assert _cer(reference, document.text) < 0.02


def test_rich_digital_pdf_cer_below_two_percent(rich_pdf: Path) -> None:
    document = extract(rich_pdf)
    reference = (
        "Informe Trimestral "
        "Este es un resumen del periodo con una tabla y una figura. "
        "Los datos se presentan de forma ordenada para facilitar la lectura. "
        "El objetivo es comprobar el emisor hibrido completo. "
        "Resultados "
        "Producto Unidades Precio Manzanas 120 2,50 Peras 80 3,10 Total 200 5,60 "
        "Figura 1: Resultados de ventas. "
        "E = mc^2"
    )
    assert _cer(reference, document.text) < 0.02
