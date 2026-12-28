"""Rebuild LaTeX for simple one-line formulas from the glyphs of a digital PDF.

Only linear formulas whose every glyph is understood are converted. Anything
else (fractions, sums, unknown symbols, prose) returns ``None`` so the caller
falls back to plain text or to the optional formula model.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass
class Glyph:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    size: float
    fontname: str


#: Horizontal gap, relative to the font size, that separates two words. TeX
#: stores no space characters: its spaces shrink to ~0.22 em, kerning is < 0.1.
WORD_GAP = 0.18
_DESCENT = 0.2
_PLAIN = set("0123456789+-=()[]/.,<>!:|'*")
_OPERATORS = tuple("+-=/<>*,:")
_COMMANDS = {
    "\u2212": "-",
    "\u00d7": r"\times",
    "\u00b7": r"\cdot",
    "\u22c5": r"\cdot",
    "\u00f7": r"\div",
    "\u00b1": r"\pm",
    "\u2264": r"\leq",
    "\u2265": r"\geq",
    "\u2260": r"\neq",
    "\u2248": r"\approx",
    "\u221e": r"\infty",
    "\u2208": r"\in",
    "\u2192": r"\to",
    "\u2202": r"\partial",
    "\u2207": r"\nabla",
    "\u00b2": "^{2}",
    "\u00b3": "^{3}",
}
_GREEK = {
    "αβγδεζηθικλμνξπρστυφχψω": (
        "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi pi rho "
        "sigma tau upsilon phi chi psi omega"
    ),
    "ΓΔΘΛΞΠΣΦΨΩ": "Gamma Delta Theta Lambda Xi Pi Sigma Phi Psi Omega",
}
for _letters, _names in _GREEK.items():
    _COMMANDS.update({c: rf"\{n}" for c, n in zip(_letters, _names.split(), strict=True)})
_COMMANDS["\u00b5"] = r"\mu"

_FUNCTIONS = {"sin", "cos", "tan", "log", "ln", "exp", "lim", "max", "min", "det"}
_WORD = re.compile(r"(?<![\\A-Za-z])[A-Za-z]{2,}")


def join_glyphs(glyphs: Sequence[Glyph]) -> str:
    """Text of glyphs sorted by ``x0``, restoring the spaces the PDF omits."""

    parts: list[str] = []
    previous: Glyph | None = None
    for glyph in glyphs:
        if (
            previous is not None
            and not previous.text.isspace()
            and not glyph.text.isspace()
            and glyph.x0 - previous.x1 > WORD_GAP * max(previous.size, glyph.size)
        ):
            parts.append(" ")
        parts.append(glyph.text)
        previous = glyph
    return "".join(parts)


def _translate(glyphs: Sequence[Glyph]) -> str | None:
    out: list[str] = []
    for char in join_glyphs(glyphs):
        if char in _PLAIN or char == " " or (char.isascii() and char.isalpha()):
            out.append(char)
        elif char in _COMMANDS:
            command = _COMMANDS[char]
            out.append(f"{command} " if command[1:].isalpha() else command)
        else:
            return None
    text = "".join(out)

    if any("mi" in glyph.fontname.lower().rpartition("+")[2] for glyph in glyphs):
        return text  # Math italic: adjacent letters are a product, not a word.
    if len(re.findall(r"(?<![\\A-Za-z])[A-Za-z]{3,}", text)) > 1:
        return None

    def word(match: re.Match[str]) -> str:
        name = match.group()
        if name in _FUNCTIONS:
            return rf"\{name} "
        return rf"\mathrm{{{name}}}" if len(name) > 2 else name

    return _WORD.sub(word, text)


def _script(glyph: Glyph, size: float, baseline: float) -> str | None:
    """``""`` on the baseline, ``"^"``/``"_"`` for scripts, ``None`` if unclear."""

    if glyph.text.isspace() or glyph.size >= size * 0.85:
        return ""
    shift = (baseline - (glyph.bottom - _DESCENT * glyph.size)) / size
    if shift > 0.2:
        return "^"
    return "_" if shift < -0.08 else None


def formula_latex(glyphs: Sequence[Glyph]) -> str | None:
    """LaTeX for a one-line formula, or ``None`` when it is not safe to guess."""

    visible = [glyph for glyph in glyphs if not glyph.text.isspace()]
    if not visible:
        return None
    size = max(glyph.size for glyph in visible)
    bottoms = sorted(glyph.bottom for glyph in visible if glyph.size >= size * 0.95)
    baseline = bottoms[len(bottoms) // 2] - _DESCENT * size

    runs: list[tuple[str, list[Glyph]]] = []
    for glyph in glyphs:
        script = _script(glyph, size, baseline)
        if script is None:
            return None
        if runs and runs[-1][0] == script:
            runs[-1][1].append(glyph)
        else:
            runs.append((script, [glyph]))

    parts: list[str] = []
    end: Glyph | None = None
    for script, run in runs:
        body = _translate(run)
        if body is None:
            return None
        if script:
            if not parts or not body.strip():
                return None
            parts[-1] = parts[-1].rstrip()
            parts.append(f"{script}{{{body.strip()}}}")
        else:
            if end is not None and run[0].x0 - end.x1 > WORD_GAP * size:
                parts.append(" ")
            parts.append(body)
        end = run[-1]
    latex = " ".join("".join(parts).split())
    if latex.startswith(_OPERATORS[1:]) and not latex.startswith("-"):
        return None
    if latex.endswith(_OPERATORS) or latex.count("(") != latex.count(")"):
        return None
    return latex


__all__ = ["WORD_GAP", "Glyph", "formula_latex", "join_glyphs"]
