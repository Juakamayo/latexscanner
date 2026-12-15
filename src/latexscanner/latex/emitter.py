"""IR -> LaTeX emitter."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from latexscanner.ir.schema import Block, BlockType, Document
from latexscanner.latex.escaping import escape, strip_bullet
from latexscanner.latex.packages import build_preamble


class OutputMode(StrEnum):
    SEMANTIC = "semantic"
    HYBRID = "hybrid"
    FAITHFUL = "faithful"


@dataclass
class EmitResult:
    tex_path: Path
    warnings: list[str] = field(default_factory=list)


_SKIPPED = {BlockType.HEADER, BlockType.FOOTER, BlockType.PAGE_NUMBER}
_TABLE_TYPES = {BlockType.TABLE, BlockType.FIGURE}


def _section_command(level: int | None) -> str:
    return {1: "section", 2: "subsection", 3: "subsubsection"}.get(level or 1, "paragraph")


def _emit_heading(block: Block) -> str:
    command = _section_command(block.level)
    return f"\\{command}{{{escape(block.text)}}}"


def _emit_list(items: list[Block]) -> str:
    cleaned = [strip_bullet(item.text) for item in items]
    ordered = bool(cleaned) and cleaned[0][1]
    environment = "enumerate" if ordered else "itemize"
    body = "\n".join(f"  \\item {escape(text)}" for text, _ in cleaned)
    return f"\\begin{{{environment}}}\n{body}\n\\end{{{environment}}}"


def emit(document: Document, out_dir: Path, mode: OutputMode = OutputMode.HYBRID) -> EmitResult:
    """Write ``main.tex`` for ``document`` into ``out_dir``."""

    if mode is OutputMode.FAITHFUL:
        raise NotImplementedError(
            "El modo 'faithful' (réplica de layout) llega en M2. Usa 'hybrid' o 'semantic'."
        )

    warnings: list[str] = []
    blocks = [block for page in document.pages for block in page.blocks]

    title: str | None = None
    first_title = next((block for block in blocks if block.type is BlockType.TITLE), None)
    if first_title is not None:
        title = first_title.text
    elif document.metadata.title:
        title = document.metadata.title

    author = document.metadata.author
    with_title = bool(title or author)

    body: list[str] = []
    list_buffer: list[Block] = []

    def flush_list() -> None:
        if list_buffer:
            body.append(_emit_list(list_buffer))
            list_buffer.clear()

    for block in blocks:
        if block.type in _SKIPPED:
            continue
        if block is first_title:
            continue
        if block.type in _TABLE_TYPES:
            warnings.append(f"Bloque {block.id} ({block.type.value}) omitido: llega en M2.")
            continue
        if not block.text.strip():
            continue

        if block.type is BlockType.LIST_ITEM:
            list_buffer.append(block)
            continue
        flush_list()

        if block.type in (BlockType.TITLE, BlockType.SECTION):
            body.append(_emit_heading(block))
        else:
            # Captions become plain paragraphs until figures/tables land in M2.
            body.append(escape(block.text))

    flush_list()

    preamble = build_preamble(document, title=title, author=author, with_title=with_title)
    parts = [preamble, r"\begin{document}"]
    if with_title:
        parts.append(r"\maketitle")
    parts.extend(body)
    parts.append(r"\end{document}")
    content = "\n\n".join(part for part in parts if part) + "\n"

    out_dir.mkdir(parents=True, exist_ok=True)
    tex_path = out_dir / "main.tex"
    tex_path.write_text(content, encoding="utf-8")

    return EmitResult(tex_path=tex_path, warnings=warnings)
