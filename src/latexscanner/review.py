"""Point out the parts of a scanned document that may have been read wrongly.

The recognizer is often sure of its mistakes: it writes "garantia" or "Osomo"
with full confidence. Its score is therefore combined with a local list of
words and their frequency, which reveals words that do not exist and accents
that were lost. Nothing is corrected: a doubt only tells where to look.

While the LaTeX is written, each doubt travels inside the text as private-use
characters, so that it survives escaping; ``extract`` turns them into positions.
"""

from __future__ import annotations

import gzip
import json
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from importlib.resources import files
from typing import Any, Literal

from latexscanner.ir.schema import Document

Level = Literal["error", "check", "handwriting"]

_LANGUAGES = {"spanish": "es", "english": "en"}
#: Centibels: an accented form four times more common than the one that was read.
_MUCH_MORE_COMMON = 60
_EDGES = ".,;:!?()[]{}\"'\u00bf\u00a1\u201c\u201d\u2018\u2019\u00ab\u00bb*-\u2013\u2014/"

_OPEN, _TEXT, _CLOSE = "\ue100", "\ue101", "\ue102"
_SHIFT = 0xE000
_MARK = re.compile(f"{_OPEN}([\ue000-\ue0ff]*){_TEXT}([^{_OPEN}{_TEXT}{_CLOSE}]*){_CLOSE}")
_ANY = re.compile(f"{_OPEN}[\ue000-\ue0ff]*{_TEXT}|{_CLOSE}")


@dataclass
class Doubt:
    """Part of the LaTeX to check. Offsets count UTF-16 units, as editors do."""

    start: int
    end: int
    level: Level
    reason: str
    text: str = ""
    score: float | None = None
    page: int | None = None
    #: Place in the original page, as fractions of its size: x0, y0, x1, y1.
    box: list[float] | None = None
    #: LaTeX that could replace this part, never applied by itself.
    suggestion: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class _Words:
    known: dict[str, int] = field(default_factory=dict)
    #: Most common spelling of each word once its accents are removed.
    usual: dict[str, str] = field(default_factory=dict)


def _plain(text: str) -> str:
    # The tilde of the n is another letter, but it is also lost by the recognizer.
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(char for char in decomposed if unicodedata.category(char) != "Mn")


@lru_cache(maxsize=2)
def _words(language: str) -> _Words | None:
    code = _LANGUAGES.get(language)
    if code is None:
        return None
    raw = files("latexscanner").joinpath("data", f"words-{code}.txt.gz").read_bytes()
    words = _Words()
    # From most to least common, so the first spelling found is the usual one.
    for line in gzip.decompress(raw).decode().splitlines():
        rarity, *group = line.split(" ")
        for word in group:
            words.known[word] = int(rarity)
            words.usual.setdefault(_plain(word), word)
    return words


def _suggest(word: str, language: str) -> str | None:
    """The usual spelling of a word that lost its accents, keeping its capitals."""

    core = word.strip(_EDGES)
    words = _words(language)
    usual = words.usual.get(_plain(core.lower())) if words is not None else None
    if usual is None or usual == core.lower():
        return None
    if core.isupper():
        usual = usual.upper()
    elif core[0].isupper():
        usual = usual[0].upper() + usual[1:]
    return word.replace(core, usual)


def judge(word: str, score: float, language: str) -> tuple[Level, str] | None:
    """Why ``word`` may be wrong, or ``None`` when nothing suggests it."""

    core = word.strip(_EDGES)
    if not any(char.isalnum() for char in core):
        return None
    if score < 0.9:
        return "error", "Se leyó con poca seguridad."
    if any(char.isdigit() for char in core):
        return ("check", "Dato con cifras leído con dudas.") if score < 0.98 else None
    words = _words(language)
    if words is not None and len(core) > 2 and core.isalpha():
        lower = core.lower()
        rarity = words.known.get(lower)
        usual = words.usual.get(_plain(lower))
        if (
            usual is not None
            and usual != lower
            and (rarity is None or rarity - words.known[usual] >= _MUCH_MORE_COMMON)
        ):
            level: Level = "check" if core.isupper() else "error"
            return level, f"Puede faltar una tilde: lo habitual es «{usual}»."
        if rarity is None:
            if core[0].islower():
                return "error", "La palabra no está en el vocabulario."
            return "check", "Nombre o palabra poco común: compruébalo."
    if score < 0.95:
        return "check", "Se leyó con alguna duda."
    return None


def mark(text: str, doubts: Iterable[dict[str, Any]]) -> str:
    """Wrap in ``text`` the words of ``doubts``, given in reading order."""

    out: list[str] = []
    position = 0
    for doubt in doubts:
        word = str(doubt.get("text", ""))
        found = _find_word(text, word, position)
        if found < 0:
            continue
        out += [text[position:found], wrap(text[found : found + len(word)], doubt)]
        position = found + len(word)
    out.append(text[position:])
    return "".join(out)


def annotate(document: Document) -> None:
    """Judge the words that the recognizer read, now that the language is known."""

    language = document.metadata.language
    for page in document.pages:
        for block in page.blocks:
            entries = [block.data]
            entries += (block.data.get("grid") or {}).get("cells", [])
            entries += block.data.get("signatures") or []
            for entry in entries:
                entry.pop("doubts", None)
                entry["page"] = page.index + 1
                if "words" in entry:
                    entry["doubts"] = _judge_words(entry["words"], language, page.index + 1)


def _judge_words(words: list[list[Any]], language: str, page: int) -> list[dict[str, Any]]:
    doubts: list[dict[str, Any]] = []
    for text, score, *box in words:
        verdict = judge(text, score, language)
        if verdict is not None:
            level, reason = verdict
            doubts.append(
                {
                    "text": text,
                    "level": level,
                    "reason": reason,
                    "score": score,
                    "page": page,
                    "box": box,
                    "suggestion": _suggest(text, language) if "tilde" in reason else None,
                }
            )
    return doubts


def mark_handwriting(content: str, entry: dict[str, Any]) -> str:
    guess = " ".join(str(entry.get("guess", "")).split())
    return wrap(
        content,
        {
            "level": "handwriting",
            "reason": f"Manuscrito sin transcribir. Lectura automática: «{guess}»."
            if guess
            else "Manuscrito sin transcribir: no se pudo leer.",
            "page": entry.get("page"),
            "box": entry.get("place"),
            "suggestion": guess or None,
        },
    )


def _find_word(text: str, word: str, start: int) -> int:
    while word:
        found = text.find(word, start)
        if found < 0:
            return -1
        end = found + len(word)
        if (found == 0 or text[found - 1].isspace()) and (end == len(text) or text[end].isspace()):
            return found
        start = found + 1
    return -1


def wrap(content: str, doubt: dict[str, Any]) -> str:
    detail = json.dumps(
        {key: value for key, value in doubt.items() if value is not None and key != "text"}
    )
    return "".join([_OPEN, *(chr(_SHIFT + ord(char)) for char in detail), _TEXT, content, _CLOSE])


def strip(content: str) -> str:
    return _ANY.sub("", content)


def _units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def extract(content: str) -> tuple[str, list[Doubt]]:
    """Remove the marks and return the clean text with the position of each doubt."""

    out: list[str] = []
    doubts: list[Doubt] = []
    length = position = 0
    for match in _MARK.finditer(content):
        before = strip(content[position : match.start()])
        out += [before, match[2]]
        length += _units(before)
        start, length = length, length + _units(match[2])
        detail = json.loads("".join(chr(ord(char) - _SHIFT) for char in match[1]))
        detail["text"] = match[2]
        doubts.append(Doubt(start=start, end=length, **detail))
        position = match.end()
    out.append(strip(content[position:]))
    return "".join(out), doubts


def relocate(before: str, after: str, doubts: Sequence[Doubt]) -> list[Doubt]:
    """Follow the doubts to ``after``, an automatic correction of ``before``."""

    if before == after:
        return list(doubts)
    shift = _units(after) - _units(before)
    moved: list[Doubt] = []
    for doubt in doubts:
        places = [_units(after[: m.start()]) for m in re.finditer(re.escape(doubt.text), after)]
        if doubt.text and places:
            start = min(places, key=lambda place: abs(place - doubt.start - shift))
            moved.append(
                Doubt(**{**doubt.as_dict(), "start": start, "end": start + doubt.end - doubt.start})
            )
    return moved


__all__ = [
    "Doubt",
    "annotate",
    "extract",
    "judge",
    "mark",
    "mark_handwriting",
    "relocate",
    "strip",
    "wrap",
]
