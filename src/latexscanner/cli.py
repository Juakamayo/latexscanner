"""Command-line interface for LaTeXScanner."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from latexscanner import __version__
from latexscanner.ingest import extract
from latexscanner.ingest.pdf import UnsupportedDocumentError
from latexscanner.ir.schema import Document
from latexscanner.latex.emitter import OutputMode, emit

app = typer.Typer(
    name="latexscanner",
    help="Convierte documentos en LaTeX (.tex) de forma local y privada.",
    no_args_is_help=True,
    add_completion=False,
)
console = Console()
err_console = Console(stderr=True)


def _summary_table(document: Document) -> Table:
    table = Table(show_header=False, box=None)
    table.add_column("campo", style="bold")
    table.add_column("valor")
    table.add_row("Páginas", str(document.page_count))
    table.add_row("Bloques", str(document.block_count))
    table.add_row("Caracteres", str(document.char_count))
    table.add_row("Capa de texto", "sí (digital)" if document.is_digital else "no (escaneado)")
    table.add_row("Tipo", document.doc_type.value)
    table.add_row("Idioma", document.metadata.language)
    if document.metadata.title:
        table.add_row("Título", document.metadata.title)
    return table


@app.command()
def convert(
    source: Annotated[
        Path,
        typer.Argument(
            help="Documento de entrada (PDF digital en M0).", exists=True, dir_okay=False
        ),
    ],
    output: Annotated[
        Path,
        typer.Option("--output", "-o", help="Carpeta de salida; se escribe main.tex dentro."),
    ] = Path("out"),
    mode: Annotated[
        str,
        typer.Option("--mode", "-m", help="Modo de salida: hybrid (por defecto) o semantic."),
    ] = "hybrid",
) -> None:
    """Convierte un documento en un proyecto LaTeX (.tex)."""

    try:
        output_mode = OutputMode(mode.lower())
    except ValueError:
        err_console.print(f"[red]Modo desconocido:[/red] {mode}. Usa 'hybrid' o 'semantic'.")
        raise typer.Exit(code=2) from None

    try:
        with console.status("Extrayendo estructura del documento..."):
            document = extract(source)
    except UnsupportedDocumentError as exc:
        err_console.print(f"[red]No se pudo procesar el documento:[/red] {exc}")
        raise typer.Exit(code=1) from None

    try:
        result = emit(document, output, output_mode)
    except NotImplementedError as exc:
        err_console.print(f"[red]Modo no disponible:[/red] {exc}")
        raise typer.Exit(code=2) from None

    console.print(_summary_table(document))
    console.print(f"\n[green]Listo:[/green] {result.tex_path}")
    for warning in result.warnings:
        console.print(f"[yellow]Aviso:[/yellow] {warning}")


@app.command()
def info(
    source: Annotated[
        Path,
        typer.Argument(help="Documento a inspeccionar.", exists=True, dir_okay=False),
    ],
) -> None:
    """Muestra qué estructura se ha detectado en un documento."""

    try:
        document = extract(source)
    except UnsupportedDocumentError as exc:
        err_console.print(f"[red]No se pudo procesar el documento:[/red] {exc}")
        raise typer.Exit(code=1) from None

    console.print(_summary_table(document))
    console.print()
    for page in document.pages:
        console.print(f"[bold]Página {page.index + 1}[/bold] ({len(page.blocks)} bloques)")
        for block in page.blocks:
            preview = block.text if len(block.text) <= 70 else block.text[:67] + "..."
            console.print(f"  [{block.type.value}] {preview}")


@app.command()
def version() -> None:
    """Muestra la versión instalada."""

    console.print(f"latexscanner {__version__}")


if __name__ == "__main__":
    app()
