"""Command-line interface for LaTeXScanner."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from latexscanner import __version__
from latexscanner.config import offline_env_enabled
from latexscanner.errors import LaTeXScannerError
from latexscanner.ingest import extract
from latexscanner.ir.schema import Document
from latexscanner.latex.emitter import OutputMode, emit
from latexscanner.models import (
    CATALOG,
    ModelSpec,
    download_bundle,
    get_spec,
    import_archive,
    install_path,
    installed_bytes,
    is_installed,
    remove_bundle,
    verify_bundle,
)
from latexscanner.verify import (
    VerifyResult,
    tex_cache_status,
    verify_tex,
    warm_tex_cache,
)

app = typer.Typer(
    name="latexscanner",
    help="Convierte documentos en LaTeX (.tex) de forma local y privada.",
    no_args_is_help=True,
    add_completion=False,
)
models_app = typer.Typer(
    help="Gestiona los modelos locales: estado, descarga explícita e importación offline.",
    no_args_is_help=True,
)
app.add_typer(models_app, name="models")
cache_app = typer.Typer(
    help="Caché local de paquetes TeX para verificación offline.",
    no_args_is_help=True,
)
app.add_typer(cache_app, name="cache")

console = Console()
err_console = Console(stderr=True)

ENGINE_HELP = "Motor: auto (por defecto), digital, ocr o docling."
DPI_HELP = "Resolución de renderizado para OCR (72-600)."


def _human_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def _print_verification(result: VerifyResult) -> None:
    for fix in result.fixes:
        console.print(f"[cyan]Autofix:[/cyan] {fix}")
    if result.ok:
        mode = "sin red" if result.offline else "con caché local"
        target = f" -> {result.pdf_path}" if result.pdf_path else ""
        console.print(
            f"[green]Verificación:[/green] OK en {result.attempts} intento(s) ({mode}){target}"
        )
        return
    console.print("[red]Verificación fallida:[/red] LaTeX no compila tras el autofix.")
    for error in result.errors[:20]:
        location = f"línea {error.line}: " if error.line is not None else ""
        console.print(f"  [red]{location}{error.message}[/red]")


def _summary_table(document: Document) -> Table:
    table = Table(show_header=False, box=None)
    table.add_column("campo", style="bold")
    table.add_column("valor")
    table.add_row("Páginas", str(document.page_count))
    table.add_row("Bloques", str(document.block_count))
    table.add_row("Caracteres", str(document.char_count))
    table.add_row("Motor", document.engine)
    table.add_row("Capa de texto", "sí (digital)" if document.is_digital else "no (escaneado)")
    table.add_row("Tipo", document.doc_type.value)
    table.add_row("Idioma", document.metadata.language)
    if document.metadata.title:
        table.add_row("Título", document.metadata.title)
    if document.metadata.author:
        table.add_row("Autor", document.metadata.author)
    return table


@app.command()
def convert(
    source: Annotated[
        Path,
        typer.Argument(
            help="Documento de entrada: PDF, PNG, JPG, TIFF, BMP o WebP.",
            exists=True,
            dir_okay=False,
        ),
    ],
    output: Annotated[
        Path,
        typer.Option("--output", "-o", help="Carpeta de salida; se escribe main.tex dentro."),
    ] = Path("out"),
    mode: Annotated[
        str,
        typer.Option(
            "--mode", "-m", help="Modo de salida: hybrid (por defecto), semantic o faithful."
        ),
    ] = "hybrid",
    engine: Annotated[str, typer.Option("--engine", "-e", help=ENGINE_HELP)] = "auto",
    dpi: Annotated[int, typer.Option("--dpi", help=DPI_HELP)] = 200,
    verify: Annotated[
        bool,
        typer.Option(
            "--verify",
            help="Compila el .tex con Tectonic y aplica autofix hasta que compile.",
        ),
    ] = False,
    offline: Annotated[
        bool,
        typer.Option(
            "--offline",
            help="Verificación sin red: usa solo la caché local de paquetes TeX.",
        ),
    ] = False,
) -> None:
    """Convierte un documento en un proyecto LaTeX (.tex)."""

    try:
        output_mode = OutputMode(mode.lower())
    except ValueError:
        err_console.print(
            f"[red]Modo desconocido:[/red] {mode}. Usa 'hybrid', 'semantic' o 'faithful'."
        )
        raise typer.Exit(code=2) from None

    try:
        assets_dir = output / "assets"
        with console.status("Procesando documento..."):
            document = extract(source, engine=engine, dpi=dpi, assets_dir=assets_dir)
        result = emit(document, output, output_mode, assets_dir=assets_dir)
    except LaTeXScannerError as exc:
        err_console.print(f"[red]No se pudo procesar el documento:[/red] {exc}")
        raise typer.Exit(code=1) from None
    except NotImplementedError as exc:
        err_console.print(f"[red]Modo no disponible:[/red] {exc}")
        raise typer.Exit(code=2) from None

    console.print(_summary_table(document))
    console.print(f"\n[green]Listo:[/green] {result.tex_path}")
    for warning in result.warnings:
        console.print(f"[yellow]Aviso:[/yellow] {warning}")
    if not verify:
        return
    try:
        with console.status("Verificando con Tectonic..."):
            verification = verify_tex(result.tex_path, offline=offline or offline_env_enabled())
    except LaTeXScannerError as exc:
        err_console.print(f"[red]No se pudo verificar:[/red] {exc}")
        raise typer.Exit(code=1) from None
    _print_verification(verification)
    if not verification.ok:
        raise typer.Exit(code=1)


@app.command()
def serve(
    port: Annotated[
        int,
        typer.Option("--port", min=1024, max=65535, help="Puerto local (solo 127.0.0.1)."),
    ] = 8765,
    jobs_dir: Annotated[
        Path | None,
        typer.Option("--jobs-dir", help="Directorio persistente de trabajos."),
    ] = None,
) -> None:
    """Inicia la API local que usa la aplicación de escritorio."""

    from latexscanner.api import server

    try:
        server.run_server(port=port, jobs_root=jobs_dir)
    except (ImportError, RuntimeError) as exc:
        err_console.print(f"[red]No se pudo iniciar la API local:[/red] {exc}")
        raise typer.Exit(code=1) from None
    except ValueError as exc:
        err_console.print(f"[red]Configuración no válida:[/red] {exc}")
        raise typer.Exit(code=2) from None


@app.command("verify")
def verify_command(
    tex_path: Annotated[
        Path,
        typer.Argument(
            help="Archivo .tex a verificar y reparar.",
            exists=True,
            dir_okay=False,
        ),
    ],
    offline: Annotated[
        bool,
        typer.Option(
            "--offline",
            help="Compilación sin red: usa solo la caché local de paquetes TeX.",
        ),
    ] = False,
    max_rounds: Annotated[
        int,
        typer.Option("--max-rounds", min=0, max=10, help="Rondas máximas de autofix."),
    ] = 3,
) -> None:
    """Compila un .tex con Tectonic, aplica autofix y deja el PDF si compila."""

    if tex_path.suffix.lower() != ".tex":
        err_console.print("[red]El archivo a verificar debe tener extensión .tex.[/red]")
        raise typer.Exit(code=2)
    try:
        with console.status("Verificando con Tectonic..."):
            verification = verify_tex(
                tex_path,
                offline=offline or offline_env_enabled(),
                max_rounds=max_rounds,
            )
    except LaTeXScannerError as exc:
        err_console.print(f"[red]No se pudo verificar:[/red] {exc}")
        raise typer.Exit(code=1) from None
    _print_verification(verification)
    if not verification.ok:
        raise typer.Exit(code=1)


@cache_app.command("status")
def cache_status_command() -> None:
    """Muestra el estado de la caché TeX local y de Tectonic."""

    status = tex_cache_status()
    table = Table(show_header=False, box=None)
    table.add_column("campo", style="bold")
    table.add_column("valor")
    table.add_row("Directorio", str(status.path))
    table.add_row("Existe", "sí" if status.exists else "no")
    table.add_row("Archivos", str(status.file_count))
    table.add_row("Tamaño", _human_size(status.size_bytes))
    table.add_row(
        "Plantillas",
        "al día"
        if status.templates_ready
        else ("desactualizadas (ejecuta 'cache warm')" if status.exists else "no preparadas"),
    )
    table.add_row(
        "Tectonic",
        f"{status.tectonic_version} ({status.tectonic_path})"
        if status.tectonic_path
        else "no disponible",
    )
    console.print(table)


@cache_app.command("warm")
def cache_warm_command() -> None:
    """Precalienta la caché TeX (operación explícita con red para uso offline)."""

    try:
        with console.status("Precalentando caché TeX (puede tardar varios minutos)..."):
            target = warm_tex_cache()
    except LaTeXScannerError as exc:
        err_console.print(f"[red]No se pudo calentar la caché TeX:[/red] {exc}")
        raise typer.Exit(code=1) from None
    console.print(f"[green]Caché TeX lista:[/green] {target}")


@app.command()
def info(
    source: Annotated[
        Path,
        typer.Argument(help="Documento a inspeccionar.", exists=True, dir_okay=False),
    ],
    engine: Annotated[str, typer.Option("--engine", "-e", help=ENGINE_HELP)] = "auto",
    dpi: Annotated[int, typer.Option("--dpi", help=DPI_HELP)] = 200,
) -> None:
    """Muestra qué estructura se ha detectado en un documento."""

    try:
        with console.status("Analizando documento..."):
            document = extract(source, engine=engine, dpi=dpi)
    except LaTeXScannerError as exc:
        err_console.print(f"[red]No se pudo procesar el documento:[/red] {exc}")
        raise typer.Exit(code=1) from None

    console.print(_summary_table(document))
    console.print()
    for page in document.pages:
        console.print(f"[bold]Página {page.index + 1}[/bold] ({len(page.blocks)} bloques)")
        for block in page.blocks:
            preview = block.text if len(block.text) <= 70 else block.text[:67] + "..."
            preview = preview.replace("\n", " ")
            extra = f" ({block.confidence:.0%})" if block.source.value == "ocr" else ""
            console.print(f"  [{block.type.value}]{extra} {preview}")


@app.command()
def version() -> None:
    """Muestra la versión instalada."""

    console.print(f"latexscanner {__version__}")


# --------------------------------------------------------------------------- models


def _model_status(spec: ModelSpec) -> str:
    installed = is_installed(spec)
    if spec.bundled:
        return "incluido (instalado)" if installed else "incluido (falta el extra ocr)"
    if installed:
        return f"instalado ({_human_size(installed_bytes(spec))})"
    return "no instalado"


def _print_models() -> None:
    table = Table(title="Modelos locales")
    table.add_column("ID", style="bold")
    table.add_column("Modelo")
    table.add_column("Tier")
    table.add_column("Licencia")
    table.add_column("Tamaño aprox.")
    table.add_column("Estado")
    for spec in CATALOG:
        table.add_row(
            spec.id,
            spec.display_name,
            spec.tier,
            spec.license,
            _human_size(spec.approx_size_bytes),
            _model_status(spec),
        )
    console.print(table)


@models_app.command("list")
def models_list() -> None:
    """Lista los modelos disponibles y su estado local."""

    _print_models()


@models_app.command("status")
def models_status() -> None:
    """Muestra el estado de los modelos locales."""

    _print_models()


@models_app.command("download")
def models_download(
    model_id: Annotated[str, typer.Argument(help="ID del modelo (ver 'models list').")],
) -> None:
    """Descarga un modelo al directorio local de modelos (única operación con red)."""

    spec = get_spec(model_id)
    if spec is None:
        valid = ", ".join(item.id for item in CATALOG)
        err_console.print(f"[red]Modelo desconocido:[/red] {model_id}. Disponibles: {valid}.")
        raise typer.Exit(code=2)
    if is_installed(spec):
        console.print(f"[green]{spec.id}[/green] ya está instalado en {install_path(spec)}")
        return
    try:
        with console.status(f"Descargando {spec.id} (puede tardar varios minutos)..."):
            target = download_bundle(spec, progress=False)
    except LaTeXScannerError as exc:
        err_console.print(f"[red]No se pudo descargar el modelo:[/red] {exc}")
        raise typer.Exit(code=1) from None
    console.print(f"[green]Modelo instalado:[/green] {target}")


@models_app.command("verify")
def models_verify(
    model_id: Annotated[
        str | None, typer.Argument(help="ID del modelo; si se omite, verifica todos.")
    ] = None,
) -> None:
    """Comprueba la integridad SHA-256 de los modelos descargados."""

    if model_id is None:
        specs = list(CATALOG)
    else:
        spec = get_spec(model_id)
        if spec is None:
            valid = ", ".join(item.id for item in CATALOG)
            err_console.print(f"[red]Modelo desconocido:[/red] {model_id}. Disponibles: {valid}.")
            raise typer.Exit(code=2)
        specs = [spec]

    failures = 0
    for spec in specs:
        problems = verify_bundle(spec)
        if not problems:
            console.print(f"[green]OK[/green] {spec.id}")
            continue
        failures += 1
        console.print(f"[red]FALLO[/red] {spec.id}: " + "; ".join(problems))
    if failures:
        raise typer.Exit(code=1)


@models_app.command("remove")
def models_remove(
    model_id: Annotated[str, typer.Argument(help="ID del modelo a eliminar.")],
) -> None:
    """Elimina un modelo descargado del disco."""

    spec = get_spec(model_id)
    if spec is None:
        valid = ", ".join(item.id for item in CATALOG)
        err_console.print(f"[red]Modelo desconocido:[/red] {model_id}. Disponibles: {valid}.")
        raise typer.Exit(code=2)
    try:
        removed = remove_bundle(spec)
    except LaTeXScannerError as exc:
        err_console.print(f"[red]No se pudo eliminar:[/red] {exc}")
        raise typer.Exit(code=1) from None
    if removed:
        console.print(f"[green]Eliminado:[/green] {model_id}")
    else:
        console.print(f"{model_id} no estaba instalado.")


@models_app.command("import")
def models_import(
    archive: Annotated[
        Path,
        typer.Argument(help="ZIP con modelos copiado desde otro equipo (USB, red interna)."),
    ],
) -> None:
    """Importa modelos sin conexión desde un archivo ZIP."""

    try:
        root = import_archive(archive)
    except LaTeXScannerError as exc:
        err_console.print(f"[red]No se pudo importar:[/red] {exc}")
        raise typer.Exit(code=1) from None
    console.print(f"[green]Modelos importados en:[/green] {root}")


if __name__ == "__main__":
    app()
