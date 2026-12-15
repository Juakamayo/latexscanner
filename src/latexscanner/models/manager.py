"""Model management: status, explicit downloads, verification and offline import."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path, PurePosixPath

from latexscanner.config import models_dir
from latexscanner.errors import ModelInstallError
from latexscanner.models.catalog import CATALOG, ModelSpec, get_spec

#: ``callback(bytes_done, total_bytes_or_None)``
ProgressCallback = Callable[[int, int | None], None]

_CHUNK = 256 * 1024
_TIMEOUT = 60.0

MANIFEST_NAME = "manifest.json"


def install_path(spec: ModelSpec) -> Path:
    return models_dir() / spec.id


def is_installed(spec: ModelSpec) -> bool:
    if spec.bundled:
        return importlib.util.find_spec(spec.id) is not None
    root = install_path(spec)
    return root.is_dir() and any(path.is_file() for path in root.rglob("*"))


def installed_bytes(spec: ModelSpec) -> int:
    root = install_path(spec)
    if spec.bundled or not root.is_dir():
        return 0
    return sum(path.stat().st_size for path in root.rglob("*") if path.is_file())


_FORMULA_ASSETS = (
    (
        "weights.pth",
        "https://github.com/lukas-blecher/LaTeX-OCR/releases/download/v0.0.1/weights.pth",
        "a63d9141c53d266cb682fb5a8bd83bd5cbe283145e0e78ebdc0f895195a1dfaa",
    ),
    (
        "image_resizer.pth",
        "https://github.com/lukas-blecher/LaTeX-OCR/releases/download/v0.0.1/image_resizer.pth",
        "1c3820659985ad142b526490bb25c23d977176ac2073591b3bddada692718458",
    ),
)


def download_bundle(spec: ModelSpec, *, progress: bool = True) -> Path:
    """Download a model bundle into the local models directory."""

    if spec.bundled:
        if is_installed(spec):
            return install_path(spec)
        raise ModelInstallError(
            f"'{spec.id}' viene incluido en el paquete Python. Instálalo con: uv sync --extra ocr"
        )

    if spec.id == "formula":
        target = install_path(spec)
        target.mkdir(parents=True, exist_ok=True)
        for name, url, expected_sha in _FORMULA_ASSETS:
            destination = target / name
            if destination.is_file() and sha256_file(destination) == expected_sha:
                continue
            try:
                download_file(url, destination, sha256=expected_sha)
            except ModelInstallError as exc:
                raise ModelInstallError(f"Fallo al descargar '{spec.id}': {exc}") from exc
        if not is_installed(spec):
            raise ModelInstallError(f"La descarga de '{spec.id}' no produjo archivos.")
        write_manifest(target, spec.id)
        return target

    if spec.id == "docling":
        try:
            from docling.utils.model_downloader import download_models
        except ImportError as exc:
            raise ModelInstallError(
                "Docling no está instalado. Instálalo con: uv sync --extra cpu"
            ) from exc

        target = install_path(spec)
        target.mkdir(parents=True, exist_ok=True)
        try:
            download_models(
                output_dir=target,
                with_layout=True,
                with_tableformer=True,
                with_form_field_classifier=False,
                with_code_formula=False,
                with_picture_classifier=False,
                with_rapidocr=True,
                progress=progress,
            )
        except Exception as exc:
            raise ModelInstallError(f"Fallo al descargar '{spec.id}': {exc}") from exc
        if not is_installed(spec):
            raise ModelInstallError(f"La descarga de '{spec.id}' no produjo archivos.")
        write_manifest(target, spec.id)
        return target

    raise ModelInstallError(f"No hay una descarga definida para '{spec.id}'.")


def remove_bundle(spec: ModelSpec) -> bool:
    """Delete a downloaded bundle. Returns False when it was not installed."""

    if spec.bundled:
        raise ModelInstallError(
            f"'{spec.id}' viene incluido en el paquete Python; "
            "desinstala el extra si no lo quieres."
        )
    root = install_path(spec)
    if not root.exists():
        return False
    shutil.rmtree(root)
    return True


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(_CHUNK):
            digest.update(block)
    return digest.hexdigest()


def write_manifest(root: Path, bundle_id: str) -> Path:
    """Record the SHA-256 of every file in a downloaded bundle.

    Written atomically (``.tmp`` + replace) so an interrupted write never
    leaves a truncated manifest that would make later verification fail.
    """

    files: dict[str, dict[str, str | int]] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        if relative == MANIFEST_NAME:
            continue
        files[relative] = {
            "sha256": sha256_file(path),
            "size": path.stat().st_size,
        }
    manifest = root / MANIFEST_NAME
    temporary = root / (MANIFEST_NAME + ".tmp")
    temporary.write_text(
        json.dumps({"bundle": bundle_id, "files": files}, indent=1, sort_keys=True),
        encoding="utf-8",
    )
    os.replace(temporary, manifest)
    return manifest


def verify_bundle(spec: ModelSpec) -> list[str]:
    """Check an installed bundle against its SHA-256 manifest.

    Returns a list of human-readable problems; an empty list means the bundle
    is intact (or bundled inside the Python package and importable).
    """

    if not is_installed(spec):
        return [f"'{spec.id}' no está instalado."]
    if spec.bundled:
        return []
    root = install_path(spec)
    manifest_path = root / MANIFEST_NAME
    if not manifest_path.is_file():
        return [f"'{spec.id}' no tiene manifiesto de integridad ({MANIFEST_NAME})."]
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        expected: dict[str, dict[str, object]] = manifest["files"]
    except (OSError, ValueError, KeyError, TypeError):
        return [f"El manifiesto de '{spec.id}' está corrupto."]

    problems: list[str] = []
    for relative, info in expected.items():
        path = root / relative
        if not path.is_file():
            problems.append(f"falta {relative}")
            continue
        digest = sha256_file(path)
        if digest != info.get("sha256"):
            problems.append(f"hash distinto en {relative}")
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        if relative != MANIFEST_NAME and relative not in expected:
            problems.append(f"archivo no listado en el manifiesto: {relative}")
    return problems


def download_file(
    url: str,
    dest: Path,
    *,
    sha256: str | None = None,
    resume: bool = True,
    timeout: float = _TIMEOUT,
    progress: ProgressCallback | None = None,
) -> Path:
    """Download ``url`` to ``dest`` with optional resume and SHA-256 check.

    The file is written to ``<dest>.part`` and only renamed when complete and
    (if given) the hash matches, so a partial or corrupt download never looks
    like a valid model.
    """

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")

    start = part.stat().st_size if resume and part.exists() else 0
    headers = {"User-Agent": "latexscanner"}
    if start:
        headers["Range"] = f"bytes={start}-"

    # URL is chosen explicitly by the user (CLI / catalog), never derived from
    # document content.
    request = urllib.request.Request(url, headers=headers)
    try:
        response = urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        raise ModelInstallError(f"HTTP {exc.code} al descargar {url}") from exc
    except urllib.error.URLError as exc:
        raise ModelInstallError(f"No se pudo descargar {url}: {exc.reason}") from exc

    with response:
        status = getattr(response, "status", 200)
        if start and status != 206:
            start = 0  # the server ignored Range: restart from scratch
        length = response.headers.get("Content-Length")
        total = int(length) + start if length and length.isdigit() else None
        done = start
        with part.open("ab" if start else "wb") as handle:
            while chunk := response.read(_CHUNK):
                handle.write(chunk)
                done += len(chunk)
                if progress is not None:
                    progress(done, total)

    if total is not None and done != total:
        raise ModelInstallError(f"Descarga incompleta para {dest.name}: {done} de {total} bytes.")

    if sha256 is not None and sha256_file(part) != sha256.lower():
        part.unlink(missing_ok=True)
        raise ModelInstallError(f"El hash SHA-256 de {dest.name} no coincide; descarga descartada.")

    part.replace(dest)
    return dest


def import_archive(archive: Path, *, dest_root: Path | None = None) -> Path:
    """Import a ZIP with models (e.g. copied from a USB drive) offline.

    Entries are extracted under ``dest_root`` (the models directory by
    default). Absolute paths and ``..`` traversal are rejected.
    """

    root = dest_root or models_dir()
    if archive.suffix.lower() != ".zip":
        raise ModelInstallError("Solo se admiten archivos .zip para la importación offline.")

    root.mkdir(parents=True, exist_ok=True)
    extracted = 0
    try:
        with zipfile.ZipFile(archive) as bundle:
            for info in bundle.infolist():
                if info.is_dir():
                    continue
                name = PurePosixPath(info.filename.replace("\\", "/"))
                if name.is_absolute() or ".." in name.parts or not name.parts:
                    raise ModelInstallError(f"Entrada insegura en el ZIP: '{info.filename}'.")
                target = root.joinpath(*name.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(info) as source, target.open("wb") as sink:
                    shutil.copyfileobj(source, sink)
                extracted += 1
    except zipfile.BadZipFile as exc:
        raise ModelInstallError(f"ZIP inválido: {archive}") from exc

    if extracted == 0:
        raise ModelInstallError("El ZIP no contenía archivos.")
    return root


__all__ = [
    "CATALOG",
    "ModelSpec",
    "download_bundle",
    "download_file",
    "get_spec",
    "import_archive",
    "install_path",
    "installed_bytes",
    "is_installed",
    "remove_bundle",
    "sha256_file",
    "verify_bundle",
    "write_manifest",
]
