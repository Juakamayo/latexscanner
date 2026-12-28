"""LaTeX escaping and Unicode normalisation."""

from __future__ import annotations

import re

_SPECIAL = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "$": r"\$",
    "&": r"\&",
    "#": r"\#",
    "_": r"\_",
    "%": r"\%",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
    "<": r"\textless{}",
    ">": r"\textgreater{}",
}

_UNICODE = {
    "\u201c": "``",  # left double quote
    "\u201d": "''",  # right double quote
    "\u201e": "``",  # low double quote
    "\u2018": "`",  # left single quote
    "\u2019": "'",  # right single quote
    "\u2013": "--",  # en dash
    "\u2014": "---",  # em dash
    "\u2026": r"\ldots{}",
    "\u00a0": "~",  # non-breaking space
    "\u00ad": "",  # soft hyphen
    "\u2212": "-",  # minus sign
    "\u2022": r"\textbullet{}",
}

_WHITESPACE = re.compile(r"[ \t\r\n]+")


def _pair_quotes(text: str) -> str:
    """Curl straight double quotes: Babel gives ``"`` another meaning in Spanish."""

    return re.sub(r'(^|[\s(\[\u00bf\u00a1\u2014\ue101-])"(?=\S)', "\\1\u201c", text).replace(
        '"', "\u201d"
    )


def escape(text: str) -> str:
    """Escape plain text so it is safe inside LaTeX text mode."""

    normalised = _pair_quotes(_WHITESPACE.sub(" ", text).strip())
    out: list[str] = []
    for char in normalised:
        if char in _UNICODE:
            out.append(_UNICODE[char])
        elif char in _SPECIAL:
            out.append(_SPECIAL[char])
        else:
            out.append(char)
    return "".join(out)


def strip_bullet(text: str) -> tuple[str, bool]:
    """Remove a leading bullet/number marker.

    Returns ``(clean_text, ordered)`` where ``ordered`` is True when the marker
    is numeric (``1.``, ``2)``...).
    """

    stripped = text.strip()
    numeric = re.match(r"^(\d+)[.)]\s+", stripped)
    if numeric:
        return stripped[numeric.end() :], True
    bullet = re.match(r"^[\u2022\u00b7\u25e6\u25aa\u25ab*\-]\s*", stripped)
    if bullet:
        return stripped[bullet.end() :], False
    return stripped, False
