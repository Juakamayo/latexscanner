"""Lightweight heuristics: is the PDF digital? What kind of document is it?"""

from __future__ import annotations

import re

from latexscanner.ir.schema import DocType

_DIGITAL_CHAR_THRESHOLD = 80

_SPANISH_HINTS = {
    "el",
    "la",
    "los",
    "las",
    "de",
    "que",
    "y",
    "en",
    "un",
    "una",
    "para",
    "con",
    "por",
    "del",
    "se",
    "su",
    "es",
    "no",
    "más",
    "como",
    "pero",
    "sus",
    "este",
    "esta",
}
_ENGLISH_HINTS = {
    "the",
    "of",
    "and",
    "to",
    "in",
    "is",
    "that",
    "for",
    "with",
    "as",
    "on",
    "by",
    "this",
    "are",
    "it",
    "from",
    "at",
    "be",
    "or",
    "an",
}

_ACADEMIC_HINTS = (
    "abstract",
    "resumen",
    "references",
    "referencias",
    "doi",
    "keywords",
    "palabras clave",
    "equation",
    "figura",
    "figure",
    "bibliography",
)
_BUSINESS_HINTS = (
    "invoice",
    "factura",
    "contrato",
    "contract",
    "subtotal",
    "total",
    "cliente",
    "client",
    "nif",
    "cif",
    "rut",
    "orden de compra",
    "purchase order",
    "presupuesto",
    "cotización",
)


def _words(text: str) -> list[str]:
    return re.findall(r"[a-záéíóúñü]+", text.lower())


def detect_language(text: str) -> str:
    """Return a Babel language name. Falls back to English."""

    words = _words(text)
    if not words:
        return "english"

    spanish = sum(1 for word in words if word in _SPANISH_HINTS)
    english = sum(1 for word in words if word in _ENGLISH_HINTS)
    if spanish == english == 0:
        return "english"
    return "spanish" if spanish >= english else "english"


def is_digital(chars_per_page: list[int]) -> bool:
    """A PDF is considered digital when pages carry a real text layer."""

    if not chars_per_page:
        return False
    average = sum(chars_per_page) / len(chars_per_page)
    return average >= _DIGITAL_CHAR_THRESHOLD


def detect_doc_type(text: str) -> DocType:
    lowered = text.lower()
    academic = sum(1 for hint in _ACADEMIC_HINTS if hint in lowered)
    business = sum(1 for hint in _BUSINESS_HINTS if hint in lowered)

    if academic == business == 0:
        return DocType.UNKNOWN
    return DocType.ACADEMIC if academic > business else DocType.BUSINESS
