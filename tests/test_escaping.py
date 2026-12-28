from __future__ import annotations

import pytest

from latexscanner.latex.escaping import escape, strip_bullet


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("100% seguro", r"100\% seguro"),
        ("A & B", r"A \& B"),
        ("#1_2", r"\#1\_2"),
        ("{x}", r"\{x\}"),
        ("$5", r"\$5"),
        ("a ~ b", r"a \textasciitilde{} b"),
        ("a ^ b", r"a \textasciicircum{} b"),
        ("c:\\ruta", r"c:\textbackslash{}ruta"),
        ("x < y > z", r"x \textless{} y \textgreater{} z"),
    ],
)
def test_escape_special_characters(raw: str, expected: str) -> None:
    assert escape(raw) == expected


def test_escape_normalises_unicode() -> None:
    assert escape("\u201cHola\u201d \u2013 mundo\u2026") == "``Hola'' -- mundo\\ldots{}"


def test_escape_collapses_whitespace() -> None:
    assert escape("  mucho   espacio \n aqui ") == "mucho espacio aqui"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("\u2022 Uno", ("Uno", False)),
        ("- Dos", ("Dos", False)),
        ("1. Tres", ("Tres", True)),
        ("2) Cuatro", ("Cuatro", True)),
        ("Sin marcador", ("Sin marcador", False)),
    ],
)
def test_strip_bullet(raw: str, expected: tuple[str, bool]) -> None:
    assert strip_bullet(raw) == expected


def test_straight_quotes_become_a_pair() -> None:
    assert escape('Proyecto "Los Álamos" y ("otro")') == "Proyecto ``Los Álamos'' y (``otro'')"
