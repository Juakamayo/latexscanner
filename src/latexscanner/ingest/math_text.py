"""Rebuild LaTeX for display formulas from the glyphs and rules of a digital PDF.

Covers scripts, fractions, square roots, big operators with limits and tall
delimiters. A formula is converted only if every glyph is understood; anything
else (matrices, unknown symbols, prose) returns ``None`` so the caller falls
back to plain text or to the optional formula model.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, replace


@dataclass
class Glyph:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    size: float
    fontname: str
    #: Vertical position of the baseline, when the PDF states it.
    baseline: float | None = None
    #: LaTeX command of the accent printed over it.
    accent: str = ""

    @property
    def base(self) -> float:
        return self.bottom - _DESCENT * self.size if self.baseline is None else self.baseline

    @property
    def center(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def is_extension(self) -> bool:
        """Whether it comes from a TeX font of large symbols, which hang down."""

        return _EXTENSION_FONT.search(self.fontname) is not None

    @property
    def middle(self) -> float:
        return self.base + 0.7 * self.size if self.is_extension else self.base - 0.25 * self.size


@dataclass(frozen=True)
class Rule:
    """Horizontal stroke: a fraction bar or the top of a root."""

    x0: float
    x1: float
    y: float


#: Horizontal gap, relative to the font size, that separates two words. TeX
#: stores no space characters: its spaces shrink to ~0.22 em, kerning is < 0.1.
WORD_GAP = 0.18
_DESCENT = 0.2
#: Height of the math axis, where fraction bars sit, above the baseline.
_AXIS = 0.25
_EXTENSION_FONT = re.compile(r"(cmex|lmex|lmmathextension)", re.IGNORECASE)
_PLAIN = set("0123456789+-=()[]/.,;<>!:|'*")
_OPERATORS = tuple("+-=/<>*:")
_NO_SCRIPTS = set("=+-<>/,;:([")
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
    "\u2209": r"\notin",
    "\u2192": r"\to",
    "\u2202": r"\partial",
    "\u2207": r"\nabla",
    "\u2032": r"\prime",
    "\u2217": "*",
    "\u2026": r"\ldots",
    "\u22ef": r"\cdots",
    "\u223c": r"\sim",
    "\u2261": r"\equiv",
    "\u221d": r"\propto",
    "\u2282": r"\subset",
    "\u2286": r"\subseteq",
    "\u222a": r"\cup",
    "\u2229": r"\cap",
    "\u2200": r"\forall",
    "\u2203": r"\exists",
    "\u2205": r"\emptyset",
    "\u21d2": r"\Rightarrow",
    "\u21d4": r"\Leftrightarrow",
    "\u2190": r"\leftarrow",
    "\u2113": r"\ell",
    "\u03f5": r"\epsilon",
    "\u03d5": r"\phi",
    "{": r"\{",
    "}": r"\}",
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

_FUNCTIONS = {"sin", "cos", "tan", "log", "ln", "exp", "lim", "max", "min", "det", "sup", "inf"}
#: Functions that take their subscript underneath in display formulas.
_LIMIT_FUNCTIONS = {"lim", "max", "min", "sup", "inf", "det"}
_STACKED = {
    "\u2211": r"\sum",
    "\u220f": r"\prod",
    "\u22c3": r"\bigcup",
    "\u22c2": r"\bigcap",
}
_ACCENTS = {
    "\u00af": r"\bar",
    "\u02c9": r"\bar",
    "\u02c6": r"\hat",
    "\u02dc": r"\tilde",
    "\u02d9": r"\dot",
    "\u20d7": r"\vec",
}
_INTEGRALS = {"\u222b": r"\int", "\u222e": r"\oint"}
_OPENING = {"(": "(", "[": "[", "{": r"\{"}
_CLOSING = {")": ("(", ")"), "]": ("[", "]"), "}": ("{", r"\}")}
#: Fixed encoding of TeX's cmex10; pdfTeX files give no Unicode for it.
_EXTENSION_CODES = {
    **dict.fromkeys((0, 16, 18, 32), "("),
    **dict.fromkeys((1, 17, 19, 33), ")"),
    **dict.fromkeys((2, 20, 34, 104), "["),
    **dict.fromkeys((3, 21, 35, 105), "]"),
    **dict.fromkeys((8, 26, 40, 110), "{"),
    **dict.fromkeys((9, 27, 41, 111), "}"),
    **dict.fromkeys((112, 113, 114, 115), "\u221a"),
    **dict.fromkeys((72, 73), "\u222e"),
    **dict.fromkeys((80, 88), "\u2211"),
    **dict.fromkeys((81, 89), "\u220f"),
    **dict.fromkeys((82, 90), "\u222b"),
    **dict.fromkeys((83, 91), "\u22c3"),
    **dict.fromkeys((84, 92), "\u22c2"),
}
_CID = re.compile(r"\(cid:(\d+)\)")


def decode_symbol(text: str, fontname: str) -> str:
    """Unicode of a large TeX symbol that the PDF identifies only by its code."""

    match = _CID.fullmatch(text)
    if match is None or _EXTENSION_FONT.search(fontname) is None:
        return text
    return _EXTENSION_CODES.get(int(match.group(1)), text)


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


def merge_negations(glyphs: list[Glyph]) -> list[Glyph]:
    """TeX prints a not-equal sign as a slash of no width followed by ``=``."""

    merged: list[Glyph] = []
    for glyph in glyphs:
        if merged and merged[-1].text == "\u0338":
            slash = merged[-1]
            negated = unicodedata.normalize("NFC", glyph.text + slash.text)
            if len(negated) == 1 and abs(glyph.x0 - slash.x0) < glyph.size:
                merged[-1] = replace(glyph, text=negated)
                continue
        merged.append(glyph)
    return merged


def _is_math_italic(glyph: Glyph) -> bool:
    name = glyph.fontname.lower().rpartition("+")[2]
    return "mi" in name or "italic" in name


def _is_upright_letter(glyph: Glyph) -> bool:
    return glyph.text.isascii() and glyph.text.isalpha() and not _is_math_italic(glyph)


@dataclass
class _Item:
    """Something that sits on the baseline and may carry scripts or limits."""

    x0: float
    x1: float
    latex: str
    base: float | None = None
    above: str = ""
    below: str = ""


@dataclass
class _Parsed:
    latex: str
    base: float


def _translate(char: str) -> str | None:
    if char in _PLAIN or (char.isascii() and char.isalpha()):
        return char
    command = _COMMANDS.get(char)
    if command is None:
        return None
    return f"{command} " if command[1:].isalpha() else command


def _take_rules(
    glyphs: list[Glyph], rules: Sequence[Rule], size: float
) -> tuple[list[Glyph], list[_Item]] | None:
    """Turn every fraction and root into one item, outermost first."""

    items: list[_Item] = []
    pending = sorted(rules, key=lambda rule: rule.x0 - rule.x1)
    tolerance = 0.15 * size
    while pending:
        rule = pending.pop(0)
        inside = [g for g in glyphs if rule.x0 - tolerance <= g.center <= rule.x1 + tolerance]
        above = [g for g in inside if g.middle < rule.y]
        below = [g for g in inside if g.middle >= rule.y]
        nested = [r for r in pending if rule.x0 - tolerance <= (r.x0 + r.x1) / 2 <= rule.x1]
        surd = next(
            (
                g
                for g in glyphs
                if g.text == "\u221a"
                and abs(g.x1 - rule.x0) <= tolerance
                and abs(g.base - rule.y) <= 0.35 * size
            ),
            None,
        )
        if surd is not None:
            degree = [g for g in glyphs if g is not surd and surd.x0 <= g.center <= surd.x1]
            index = _script_latex(degree)
            body = _parse(below, nested)
            if above or index is None or body is None or any(g.size > 0.8 * size for g in degree):
                return None
            taken = [*below, *degree, surd]
            order = f"[{index}]" if index else ""
            items.append(_Item(surd.x0, rule.x1, rf"\sqrt{order}{{{body.latex}}}", body.base))
        else:
            top = _parse(above, [r for r in nested if r.y < rule.y])
            bottom = _parse(below, [r for r in nested if r.y >= rule.y])
            if top is None or bottom is None:
                return None
            widest = max(
                max(g.x1 for g in part) - min(g.x0 for g in part) for part in (above, below)
            )
            if rule.x1 - rule.x0 > widest + 0.5 * size:
                return None  # A bar is as wide as its content; table lines stick out.
            taken = inside
            items.append(
                _Item(
                    rule.x0,
                    rule.x1,
                    rf"\frac{{{top.latex}}}{{{bottom.latex}}}",
                    rule.y + _AXIS * size,
                )
            )
        glyphs = [g for g in glyphs if not any(g is t for t in taken)]
        pending = [r for r in pending if r not in nested]
    return glyphs, items


def _take_limits(
    glyphs: list[Glyph], operator: _Item, size: float, base: float
) -> list[Glyph] | None:
    """Move the small glyphs centered over and under ``operator`` into it."""

    for side in ("above", "below"):
        far = [
            g
            for g in glyphs
            if g.size < size * 0.85
            and (base - g.base if side == "above" else g.base - base) > 0.5 * size
        ]
        clusters: list[list[Glyph]] = []
        for glyph in sorted(far, key=lambda g: g.x0):
            if clusters and glyph.x0 - clusters[-1][-1].x1 <= 0.5 * size:
                clusters[-1].append(glyph)
            else:
                clusters.append([glyph])
        for cluster in clusters:
            middle = (cluster[0].x0 + max(g.x1 for g in cluster)) / 2
            if abs(middle - (operator.x0 + operator.x1) / 2) > 0.3 * size:
                continue
            limit = _parse(cluster, ())
            if limit is None:
                return None
            setattr(operator, side, limit.latex)
            glyphs = [g for g in glyphs if not any(g is t for t in cluster)]
            break
    return glyphs


def _baseline_items(glyphs: list[Glyph], size: float) -> list[_Item] | None:
    """Items for the full-size glyphs: symbols, and words set in upright type."""

    items: list[_Item] = []
    index = 0
    while index < len(glyphs):
        glyph = glyphs[index]
        end = index + 1
        if _is_upright_letter(glyph):
            while (
                end < len(glyphs)
                and _is_upright_letter(glyphs[end])
                and glyphs[end].x0 - glyphs[end - 1].x1 <= WORD_GAP * size
            ):
                end += 1
        word = "".join(g.text for g in glyphs[index:end])
        latex: str | None
        if glyph.is_extension:
            symbol = _STACKED.get(word) or _INTEGRALS.get(word)
            if symbol is not None:
                latex = f"{symbol} "
            elif word in _OPENING:
                latex = rf"\left{_OPENING[word]}"
            elif word in _CLOSING:
                latex = rf"\right{_CLOSING[word][1]}"
            else:
                return None
        elif word in _FUNCTIONS:
            latex = rf"\{word} "
        elif len(word) > 2 and word.isalpha():
            latex = rf"\mathrm{{{word}}}"
        elif len(word) > 1 and word.isalpha():
            latex = word
        else:
            latex = _translate(word)
        if latex is None or (glyph.accent and len(word) > 1):
            return None
        if glyph.accent:
            latex = f"{glyph.accent}{{{latex.strip()}}}"
        items.append(_Item(glyph.x0, glyphs[end - 1].x1, latex))
        index = end
    return items


def _balanced(glyphs: Sequence[Glyph]) -> bool:
    """Whether tall delimiters pair up, as ``\\left`` and ``\\right`` require."""

    stack: list[str] = []
    for glyph in glyphs:
        if not glyph.is_extension:
            continue
        if glyph.text in _OPENING:
            stack.append(glyph.text)
        elif glyph.text in _CLOSING and (not stack or stack.pop() != _CLOSING[glyph.text][0]):
            return False
    return not stack


def _attach_accents(glyphs: list[Glyph]) -> list[Glyph] | None:
    """Merge accents with the letter they are printed over."""

    accents = [g for g in glyphs if g.text in _ACCENTS]
    letters = [g for g in glyphs if g.text not in _ACCENTS]
    for accent in accents:
        found = [
            index
            for index, g in enumerate(letters)
            if g.x0 <= accent.center <= g.x1 + 0.1 * g.size
            and abs(g.size - accent.size) < 0.1 * g.size
            and abs(g.base - accent.base) < 0.4 * g.size
        ]
        if len(found) != 1 or letters[found[0]].accent:
            return None
        letters[found[0]] = replace(letters[found[0]], accent=_ACCENTS[accent.text])
    return letters


def _script_latex(glyphs: list[Glyph]) -> str | None:
    if not glyphs:
        return ""
    parsed = _parse(glyphs, ())
    return parsed.latex if parsed is not None else None


def _parse(glyphs: Sequence[Glyph], rules: Sequence[Rule]) -> _Parsed | None:
    visible = _attach_accents([glyph for glyph in glyphs if not glyph.text.isspace()])
    if not visible:
        return None
    size = max(g.size for g in [g for g in visible if not g.is_extension] or visible)
    taken = _take_rules(visible, rules, size)
    if taken is None:
        return None
    remaining, items = taken
    remaining.sort(key=lambda g: g.x0)

    full_size = [g for g in remaining if g.size >= size * 0.85 and not g.is_extension]
    if full_size:
        bases = sorted(g.base for g in full_size)
        base = bases[len(bases) // 2]
    elif items and items[0].base is not None:
        base = items[0].base
    else:
        return None  # Nothing states where the baseline is.
    if any(abs(g.base - base) > 0.1 * size for g in full_size) or any(
        item.base is not None and abs(item.base - base) > 0.2 * size for item in items
    ):
        return None  # Several lines, or a fraction used as a script.

    on_line = [g for g in remaining if g.size >= size * 0.85]
    if not _balanced(on_line):
        return None
    symbols = _baseline_items(on_line, size)
    if symbols is None:
        return None
    scripts: list[Glyph] = [g for g in remaining if g.size < size * 0.85]
    for item in symbols:
        name = item.latex.strip()
        if name in _STACKED.values() or name[1:] in _LIMIT_FUNCTIONS:
            left = _take_limits(scripts, item, size, base)
            if left is None:
                return None
            scripts = left

    items = sorted([*items, *symbols], key=lambda item: item.x0)
    out: list[str] = []
    end = 0.0
    for index, item in enumerate(items):
        until = items[index + 1].x0 if index + 1 < len(items) else float("inf")
        above: list[Glyph] = []
        below: list[Glyph] = []
        for glyph in scripts:
            if not item.x0 < glyph.x0 + 0.05 * size <= until:
                continue
            rise = (base - glyph.base) / size
            if 0.2 < rise < 1.3:
                above.append(glyph)
            elif -1.3 < rise < -0.08:
                below.append(glyph)
            else:
                return None
        scripts = [g for g in scripts if not any(g is t for t in (*above, *below))]
        upper, lower = _script_latex(above), _script_latex(below)
        if upper is None or lower is None or (upper and item.above) or (lower and item.below):
            return None
        if (upper or lower) and item.latex.strip() in _NO_SCRIPTS:
            return None
        upper, lower = upper or item.above, lower or item.below
        if index and item.x0 - end > WORD_GAP * size:
            out.append(" ")
        out.append(item.latex.rstrip() if upper or lower else item.latex)
        if lower:
            out.append(f"_{{{lower}}}")
        if upper:
            out.append(f"^{{{upper}}}")
        end = max([item.x1, *(g.x1 for g in (*above, *below))])
    if scripts:
        return None
    return _Parsed(" ".join("".join(out).split()), base)


def formula_latex(glyphs: Sequence[Glyph], rules: Sequence[Rule] = ()) -> str | None:
    """LaTeX for a display formula, or ``None`` when it is not safe to guess."""

    parsed = _parse(glyphs, rules)
    if parsed is None:
        return None
    latex = parsed.latex
    if latex.count(r"\mathrm{") > 1:
        return None  # Prose.
    if latex.startswith(_OPERATORS[1:]) and not latex.startswith("-"):
        return None
    if latex.endswith(_OPERATORS) or latex.count("(") != latex.count(")"):
        return None
    return latex


#: Fonts that TeX and Word use only inside formulas.
_MATH_FONT = re.compile(
    r"(cmmi|cmsy|cmex|cmbsy|cmmib|msam|msbm|lmmi|lmsy|lmex|lmmath|mtmi|mtsy|mtex|cambriamath)",
    re.IGNORECASE,
)
_BULLETS = set("\u2022\u25e6\u25aa\u25cf\u22c4")
#: ``(kind, value)`` with kind ``text``, ``math`` (LaTeX), ``superscript`` or ``subscript``.
Span = tuple[str, str]


def _glyph_kinds(glyphs: Sequence[Glyph], size: float) -> list[str]:
    """``M`` for math, ``T`` for text and ``N`` for what may belong to either."""

    kinds: list[str] = []
    for glyph in glyphs:
        if glyph.text in _BULLETS:
            kinds.append("T")
        elif _MATH_FONT.search(glyph.fontname) or (
            glyph.size < size * 0.85 and not glyph.text.isspace()
        ):
            kinds.append("M")
        elif glyph.text.isspace() or glyph.text in _PLAIN or glyph.text in _COMMANDS:
            kinds.append("N")
        else:
            kinds.append("T")
    for match in re.finditer(r"T+", "".join(kinds)):
        word = "".join(glyph.text for glyph in glyphs[match.start() : match.end()])
        if word in _FUNCTIONS:
            kinds[match.start() : match.end()] = "N" * len(word)
    return kinds


def _trim(glyphs: Sequence[Glyph], kinds: list[str], start: int, end: int) -> tuple[int, int]:
    """Give back to the text the neutral glyphs around a formula."""

    def gap(index: int) -> bool:
        return glyphs[index].x0 - glyphs[index - 1].x1 > WORD_GAP * glyphs[index].size

    joiners = set("+-=<>/\u2212\u2260\u2264\u2265\u2248\u00b1\u00d7\u00b7\u2192\u2208\u2209")
    first = next(i for i in range(start, end) if kinds[i] == "M")
    last = next(i for i in reversed(range(start, end)) if kinds[i] == "M")
    # A neighbour stays when it touches the formula or an operator links it.
    left = first
    while left > start:
        char = glyphs[left - 1].text
        if char.isspace() or char in ",;:.!'":
            break
        if gap(left) and char not in joiners and glyphs[left].text not in joiners:
            break
        left -= 1
    right = last + 1
    while right < end:
        char = glyphs[right].text
        if char.isspace():
            break
        if gap(right) and char not in joiners and glyphs[right - 1].text not in joiners:
            break
        right += 1
    while right > last + 1 and glyphs[right - 1].text in ".,;:!'-":
        right -= 1

    def count(chars: str) -> int:
        return sum(g.text in chars for g in glyphs[left:right])

    while right > last + 1 and glyphs[right - 1].text in ")]" and count(")]") > count("(["):
        right -= 1
    while left < first and glyphs[left].text in "([" and count("([") > count(")]"):
        left += 1
    return left, right


def inline_spans(glyphs: Sequence[Glyph], size: float, rules: Sequence[Rule] = ()) -> list[Span]:
    """Split a line of text, sorted by ``x0``, into text and inline formulas."""

    kinds = _glyph_kinds(glyphs, size)
    spans: list[Span] = []
    done = 0

    def add_text(until: int) -> None:
        if until > done:
            text = join_glyphs(glyphs[done:until])
            if done and glyphs[done].x0 - max(g.x1 for g in glyphs[:done][-6:]) > WORD_GAP * size:
                text = f" {text}"
            spans.append(("text", text))

    for match in re.finditer(r"[MN]+", "".join(kinds)):
        if "M" not in match.group():
            continue
        start, end = _trim(glyphs, kinds, match.start(), match.end())
        part = glyphs[start:end]
        inner = [
            rule
            for rule in rules
            if part[0].x0 - 0.2 * size <= rule.x0
            and rule.x1 <= max(g.x1 for g in part) + 0.2 * size
        ]
        kind, value = "math", ""
        if all(g.size < size * 0.85 for g in part) and not inner:
            bases = sorted(g.base for g in glyphs if g.size >= size * 0.85)
            rise = bases[len(bases) // 2] - part[0].base if bases else 0.0
            if abs(rise) < 0.08 * size:
                continue
            kind = "superscript" if rise > 0 else "subscript"
            value = join_glyphs(part)
        else:
            parsed = _parse(part, inner)
            if parsed is None or r"\mathrm{" in parsed.latex:
                continue
            value = parsed.latex
        add_text(start)
        if start and glyphs[start].x0 - glyphs[start - 1].x1 > WORD_GAP * size:
            spans.append(("text", " "))
        spans.append((kind, value))
        done = end
    add_text(len(glyphs))
    return spans


__all__ = [
    "WORD_GAP",
    "Glyph",
    "Rule",
    "Span",
    "decode_symbol",
    "formula_latex",
    "inline_spans",
    "join_glyphs",
    "merge_negations",
]
