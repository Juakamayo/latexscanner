"""Preamble generation: only load the packages the document actually needs."""

from __future__ import annotations

from collections.abc import Sequence

from latexscanner.ir.schema import BlockType, Document
from latexscanner.latex.escaping import escape


def required_packages(document: Document, *, faithful: bool = False) -> list[str]:
    types = {block.type for page in document.pages for block in page.blocks}
    packages: list[str] = []
    if BlockType.FIGURE in types:
        packages.append("graphicx")
    if BlockType.FORMULA in types:
        packages.append("amsmath")
    if BlockType.TABLE in types:
        packages.extend(["booktabs", "array", "tabularx"])
    if faithful:
        packages.extend(["geometry", "textpos"])
    return packages


def _font_lines() -> list[str]:
    return [
        r"\usepackage{iftex}",
        r"\ifPDFTeX",
        r"  \usepackage[utf8]{inputenc}",
        r"  \usepackage[T1]{fontenc}",
        r"  \usepackage{lmodern}",
        r"\else",
        r"  \usepackage{fontspec}",
        r"\fi",
        "",
    ]


def build_preamble(
    document: Document,
    *,
    title: str | None,
    authors: Sequence[str] = (),
    date: str = "",
    with_title: bool,
    faithful: bool = False,
) -> str:
    language = document.metadata.language or "english"

    if faithful:
        first = document.pages[0] if document.pages else None
        width = first.width if first is not None else 595.28
        height = first.height if first is not None else 841.89
        lines = [
            r"\documentclass{article}",
            rf"\usepackage[paperwidth={width:.2f}bp,paperheight={height:.2f}bp,margin=0pt]"
            r"{geometry}",
            "",
            *_font_lines(),
            rf"\usepackage[{language}]{{babel}}",
            r"\usepackage[absolute,overlay]{textpos}",
            r"\TPGrid{1000}{1000}",
        ]
        for package in required_packages(document, faithful=True):
            if package in {"geometry", "textpos"}:
                continue
            lines.append(rf"\usepackage{{{package}}}")
        lines.extend(
            [
                r"\usepackage[hidelinks]{hyperref}",
                r"\pagestyle{empty}",
                r"\setlength{\parindent}{0pt}",
                r"\setlength{\parskip}{0pt}",
                "",
            ]
        )
        return "\n".join(lines)

    lines = [
        r"\documentclass[11pt,a4paper]{article}",
        "",
        *_font_lines(),
        rf"\usepackage[{language}]{{babel}}",
    ]

    for package in required_packages(document):
        lines.append(rf"\usepackage{{{package}}}")

    lines.extend(
        [
            r"\usepackage[hidelinks]{hyperref}",
            "",
        ]
    )

    if with_title:
        lines.append(rf"\title{{{escape(title or '')}}}")
        if authors:
            lines.append(rf"\author{{{r' \\ '.join(escape(author) for author in authors)}}}")
        lines.append(rf"\date{{{escape(date)}}}")
        lines.append("")

    return "\n".join(lines)
