"""Preamble generation: only load the packages the document actually needs."""

from __future__ import annotations

from latexscanner.ir.schema import BlockType, Document
from latexscanner.latex.escaping import escape


def required_packages(document: Document) -> list[str]:
    types = {block.type for page in document.pages for block in page.blocks}
    packages: list[str] = []
    if BlockType.FIGURE in types:
        packages.append("graphicx")
    if BlockType.FORMULA in types:
        packages.append("amsmath")
    if BlockType.TABLE in types:
        packages.extend(["booktabs", "array", "tabularx"])
    return packages


def build_preamble(
    document: Document,
    *,
    title: str | None,
    author: str | None,
    with_title: bool,
) -> str:
    language = document.metadata.language or "english"
    lines = [
        r"\documentclass[11pt,a4paper]{article}",
        "",
        r"\usepackage{iftex}",
        r"\ifPDFTeX",
        r"  \usepackage[utf8]{inputenc}",
        r"  \usepackage[T1]{fontenc}",
        r"  \usepackage{lmodern}",
        r"\else",
        r"  \usepackage{fontspec}",
        r"\fi",
        "",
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
        if author:
            lines.append(rf"\author{{{escape(author)}}}")
        lines.append(r"\date{}")
        lines.append("")

    return "\n".join(lines)
