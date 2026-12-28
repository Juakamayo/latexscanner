from __future__ import annotations

from typing import Any

import pytest

from latexscanner.latex.escaping import escape
from latexscanner.review import extract, judge, mark, relocate


@pytest.mark.parametrize(
    ("word", "score", "level"),
    [
        ("garantía", 0.999, None),
        ("días,", 0.999, None),
        ("«acuerdos»", 0.999, None),
        ("$42.199", 0.999, None),
        ("N°", 0.999, None),
        ("—", 0.2, None),
        # The recognizer is sure of these mistakes.
        ("garantia", 1.0, "error"),
        ("dias", 1.0, "error"),
        ("articulto", 1.0, "error"),
        ("Osomo", 1.0, "check"),
        ("DIRECCION", 1.0, "check"),
        ("$42.199", 0.96, "check"),
        ("contrato", 0.7, "error"),
    ],
)
def test_judge_spanish_words(word: str, score: float, level: str | None) -> None:
    verdict = judge(word, score, "spanish")
    assert (verdict[0] if verdict else None) == level


def test_without_a_vocabulary_only_the_score_counts() -> None:
    assert judge("Vertragsnummer", 1.0, "german") is None
    assert judge("Vertragsnummer", 0.6, "german") is not None


def test_doubts_survive_escaping_and_give_editor_offsets() -> None:
    doubts: list[dict[str, Any]] = [
        {"text": '"dias', "level": "error", "reason": "Tilde", "score": 0.99, "page": 2},
        {"text": "50%", "level": "check", "reason": "Cifra", "box": [0.1, 0.2, 0.3, 0.4]},
    ]
    # The emoji takes two units in the editor.
    content = "😀 " + escape(mark('Plazo de "dias hábiles" y 50% más', doubts))
    text, found = extract(content)
    assert text == r"😀 Plazo de ``dias hábiles'' y 50\% más"
    units = text.encode("utf-16-le")
    pieces = [units[2 * d.start : 2 * d.end].decode("utf-16-le") for d in found]
    assert pieces == ["``dias", r"50\%"] == [d.text for d in found]
    assert found[0].page == 2
    assert found[1].box == [0.1, 0.2, 0.3, 0.4]


def test_only_whole_words_are_marked() -> None:
    doubt = {"text": "sol", "level": "check", "reason": ""}
    text, found = extract(mark("solo el sol", [doubt]))
    assert text == "solo el sol"
    assert [(d.start, d.end) for d in found] == [(8, 11)]


def test_doubts_follow_an_automatic_correction() -> None:
    before, doubts = extract(
        mark("uno dias dos", [{"text": "dias", "level": "check", "reason": ""}])
    )
    after = "\\usepackage{x}\n" + before
    (moved,) = relocate(before, after, doubts)
    assert after[moved.start : moved.end] == "dias"
    assert relocate(before, "uno dos", doubts) == []
